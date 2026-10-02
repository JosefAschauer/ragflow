"""Fixture semantics only; importing the harness does not run the fork."""
import ast
from pathlib import Path
import unittest

import python_oracle_trial as trial


class ModelFixtureTests(unittest.TestCase):
    def test_exact_lookup_and_restore_inherited_method(self):
        class Parent:
            @classmethod
            def get_by_id(cls, model_id):
                raise RuntimeError("SQL guard")
        class Model(Parent):
            pass
        events = []
        with trial.deepdoc_model_lookup(Model, lambda op, **kw: events.append((op, kw))):
            self.assertEqual((False, None), Model.get_by_id("DeepDOC"))
            with self.assertRaisesRegex(RuntimeError, "Unapproved tenant-model"):
                Model.get_by_id("any-other-id")
        self.assertNotIn("get_by_id", Model.__dict__)
        with self.assertRaisesRegex(RuntimeError, "SQL guard"):
            Model.get_by_id("DeepDOC")
        self.assertEqual("model.lookup", events[0][0])
        self.assertEqual(False, events[0][1]["found"])

    def test_restore_own_method_on_failure(self):
        class Model:
            @staticmethod
            def get_by_id(model_id):
                return "original"
        original = Model.__dict__["get_by_id"]
        with self.assertRaises(ValueError):
            with trial.deepdoc_model_lookup(Model, lambda *_args, **_kw: None):
                raise ValueError("parser failed")
        self.assertIs(original, Model.__dict__["get_by_id"])

    def test_sql_and_network_guards_remain(self):
        assert trial.__file__ is not None
        source = Path(trial.__file__).read_text()
        ast.parse(source)
        for expression in ("peewee.Database.execute_sql = deny", "peewee.Database.connect = deny",
                           '"socket.connect", "socket.bind", "socket.getaddrinfo"',
                           '"layout_recognize": "DeepDOC"', 'parser_id="naive"'):
            self.assertIn(expression, source)
        with self.assertRaisesRegex(RuntimeError, "Unapproved side-effect"):
            trial.deny()


if __name__ == "__main__":
    unittest.main()
