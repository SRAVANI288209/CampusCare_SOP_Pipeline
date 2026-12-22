import unittest

from schemas.errors import MalformedOutputError
from schemas.models import ALLOWED_TRANSITIONS, TaskState
from schemas.validation import parse_llm_json, validate_against


class SchemaTests(unittest.TestCase):
    def test_valid_object(self):
        self.assertEqual(validate_against({"a": "x", "b": [1]}, {"a": "str", "b": "list"}), [])

    def test_missing_and_wrong_type(self):
        errs = validate_against({"a": 1}, {"a": "str", "b": "list"})
        self.assertEqual(len(errs), 2)

    def test_optional_field(self):
        self.assertEqual(validate_against({}, {"a": "?str"}), [])

    def test_bool_is_not_int(self):
        self.assertTrue(validate_against({"n": True}, {"n": "int"}))

    def test_list_of_str(self):
        self.assertTrue(validate_against({"l": ["a", 1]}, {"l": "list[str]"}))

    def test_parse_fenced_json(self):
        self.assertEqual(parse_llm_json('```json\n{"a": 1}\n```'), {"a": 1})

    def test_parse_malformed_raises(self):
        for bad in ["", "not json {", "[1,2]"]:
            with self.assertRaises(MalformedOutputError):
                parse_llm_json(bad)

    def test_state_machine_has_no_exit_from_approved(self):
        self.assertEqual(ALLOWED_TRANSITIONS[TaskState.APPROVED], set())
        self.assertNotIn(TaskState.APPROVED, ALLOWED_TRANSITIONS[TaskState.IN_PROGRESS])


if __name__ == "__main__":
    unittest.main()
