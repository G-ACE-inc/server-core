"""Mapping-history validation regression through the existing Runtime."""
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
from cu40_next_runtime import Runtime, Conflict, ENGINE, digest


class MappingHistoryValidationTests(unittest.TestCase):
    def setUp(self):
        owner='https://github.com/G-ACE-inc/server-core/issues/445'
        scope={'current':owner,'intent':'test mapping history'}
        original={'a':{'depends_on':[],'requirements':['r']},
                  'b':{'depends_on':['a'],'requirements':['r']}}
        replacement={'depends_on':[],'requirements':['r']}
        rebound={'depends_on':['c'],'requirements':['r']}
        actions={**original,'b':rebound,'c':replacement}
        goal={'objective':'test','scope':scope,'requirements':{'r':{'status':'MISSING'}},'actions':actions}
        definition={'objective':goal['objective'],'scope':scope,'requirements':goal['requirements'],
                    'requirement_order':['r'],'actions_digest':digest(original)}
        event={'added':['c'],'retired':['a'],'before':digest(original),'revision':3,
               'dependency_rebindings':{'b':{'before':original['b'],'after':rebound}}}
        self.snapshot={'snapshot_schema':'cu40-next.snapshot.v2','engine':ENGINE,'owner_current':owner,
            'goal':goal,'goal_definition':definition,'goal_digest':digest(definition),'goal_identity':'g',
            'mapping_digest':digest(actions),'mapping_history':[event],'revision':4,
            'turn':{'scope':scope,'blocked_actions':{'a':'SUPERSEDED'}},'intents':{},'observations':{}}
        self.runtime=Runtime(SimpleNamespace(isolated_only=True,operation_lock=lambda _:None),owner,None,{},gate=None)

    def test_unchanged_history_reuses_only_mapping_chain(self):
        with patch.object(self.runtime,'_replay_mapping_history',wraps=self.runtime._replay_mapping_history) as replay:
            self.runtime._validate_snapshot(deepcopy(self.snapshot))
            self.runtime._validate_snapshot({**deepcopy(self.snapshot),'revision':5})
            self.assertEqual(replay.call_count,1)
            # Current revision and retired obligations are not cached.
            with self.assertRaisesRegex(Conflict,'MAPPING_HISTORY_CHAIN_INVALID'):
                self.runtime._validate_snapshot({**deepcopy(self.snapshot),'revision':3})
            s=deepcopy(self.snapshot);s['turn']['blocked_actions']={}
            with self.assertRaisesRegex(Conflict,'MAPPING_HISTORY_CHAIN_INVALID'):
                self.runtime._validate_snapshot(s)
            s=deepcopy(self.snapshot);s['turn']['completed_actions']=['b']
            with self.assertRaisesRegex(Conflict,'COMPLETED_ACTION_EVIDENCE_INVALID'):
                self.runtime._validate_snapshot(s)
            s=deepcopy(self.snapshot);s['turn']['pending_actions']={'b':'next-x'}
            with self.assertRaisesRegex(Conflict,'PENDING_BINDINGS_INVALID'):
                self.runtime._validate_snapshot(s)
            self.assertEqual(replay.call_count,1)

    def test_same_revision_changed_mapping_and_history_do_not_reuse_proof(self):
        self.runtime._validate_snapshot(deepcopy(self.snapshot))
        with patch.object(self.runtime,'_replay_mapping_history',wraps=self.runtime._replay_mapping_history) as replay:
            s=deepcopy(self.snapshot);s['mapping_history'][0]['before']='f'*64
            with self.assertRaisesRegex(Conflict,'MAPPING_HISTORY_CHAIN_INVALID'):
                self.runtime._validate_snapshot(s)
            s=deepcopy(self.snapshot);s['goal']['actions']['c']['description']='changed'
            s['mapping_digest']=digest(s['goal']['actions'])
            # The previous format allows newly introduced actions to have an
            # updated digest when independently bound by the current mapping.
            # A different mapping must still replay, not reuse the old proof.
            self.runtime._validate_snapshot(s)
            s=deepcopy(self.snapshot);s['goal']['actions']['a']['description']='changed original'
            s['mapping_digest']=digest(s['goal']['actions'])
            with self.assertRaisesRegex(Conflict,'ORIGINAL_MAPPING_DRIFT'):
                self.runtime._validate_snapshot(s)
            self.runtime._validate_snapshot(deepcopy(self.snapshot))
            self.assertEqual(replay.call_count,4)

    def test_changed_original_definition_replays_even_same_mapping(self):
        self.runtime._validate_snapshot(deepcopy(self.snapshot))
        s=deepcopy(self.snapshot);s['goal_definition']['actions_digest']='f'*64
        s['goal_digest']=digest(s['goal_definition'])
        with self.assertRaisesRegex(Conflict,'ORIGINAL_MAPPING_DRIFT'):
            self.runtime._validate_snapshot(s)

if __name__=='__main__':unittest.main()
