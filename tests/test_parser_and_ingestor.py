import os
import sys
import types
import unittest

# Allow importing the addon package from its parent directory
ADDON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG_NAME = "staging_addon_pkg"

if PKG_NAME not in sys.modules:
    pkg = types.ModuleType(PKG_NAME)
    pkg.__path__ = [ADDON_DIR]
    sys.modules[PKG_NAME] = pkg

from staging_addon_pkg.importer_parser import (  # noqa: E402
    field_html_to_plain_text,
    parse_payload,
)
from staging_addon_pkg.ingestor import process_staging_notes  # noqa: E402


class MockNote:
    def __init__(self, notetype, nid=1):
        self.notetype = notetype
        self.id = nid
        self.fields = {f["name"]: "" for f in notetype["flds"]}
        self.tags = []
        self.guid = ""

    def __getitem__(self, key):
        return self.fields[key]

    def __setitem__(self, key, value):
        self.fields[key] = value

    def add_tag(self, tag):
        if tag not in self.tags:
            self.tags.append(tag)


class MockModels:
    def __init__(self):
        self._by_name = {}
        self._by_id = {}

    def add_model(self, mid, name, field_names):
        m = {
            "id": mid,
            "name": name,
            "flds": [{"name": fn} for fn in field_names],
        }
        self._by_name[name] = m
        self._by_id[mid] = m

    def by_name(self, name):
        return self._by_name.get(name)

    def get(self, mid):
        return self._by_id.get(mid)


class MockDecks:
    def __init__(self):
        self._by_name = {"Default": 1}
        self._by_id = {1: {"id": 1, "name": "Default"}}
        self._next_id = 2

    def id(self, name):
        if name not in self._by_name:
            did = self._next_id
            self._next_id += 1
            self._by_name[name] = did
            self._by_id[did] = {"id": did, "name": name}
        return self._by_name[name]

    def get(self, did):
        return self._by_id.get(did)


class MockCollection:
    def __init__(self):
        self.models = MockModels()
        self.decks = MockDecks()
        self.notes = {}
        self.added_notes = []  # list of (MockNote, deck_id)
        self._next_nid = 100

    def new_note(self, notetype):
        nid = self._next_nid
        self._next_nid += 1
        return MockNote(notetype, nid=nid)

    def add_note(self, note, deck_id):
        self.notes[note.id] = note
        self.added_notes.append((note, deck_id))

    def get_note(self, nid):
        return self.notes[nid]

    def update_note(self, note):
        self.notes[note.id] = note

    def find_notes(self, query):
        # Supports '"note:<name>"'
        if query.startswith('"note:') and query.endswith('"'):
            target = query[6:-1]
            return [
                nid
                for nid, n in self.notes.items()
                if n.notetype["name"] == target
            ]
        return []


class TestParserAndIngestor(unittest.TestCase):
    def test_html_to_plain_text_and_multiline_csv(self):
        raw_html = (
            "<div>#separator:semicolon</div>"
            "<div>#html:true</div>"
            "<div>#notetype:Basic</div>"
            "<div>#deck:Physics::Mechanics</div>"
            '<div>hello;"this is<br>a ""quoted""<br>multiline"</div>'
        )
        plain = field_html_to_plain_text(raw_html)
        res = parse_payload(plain)
        self.assertEqual(res.headers.separator, ";")
        self.assertTrue(res.headers.html)
        self.assertEqual(res.headers.notetype, "Basic")
        self.assertEqual(res.headers.deck, "Physics::Mechanics")
        self.assertEqual(len(res.records), 1)
        self.assertEqual(res.records[0].fields[0], "hello")
        self.assertEqual(res.records[0].fields[1], 'this is\na "quoted"\nmultiline')

    def test_dynamic_multi_notetype_and_partial_success(self):
        col = MockCollection()
        col.models.add_model(1, "Staging Queue", ["Payload", "StatusLog"])
        col.models.add_model(2, "Basic", ["Front", "Back"])
        col.models.add_model(3, "Cloze", ["Text", "Extra"])

        staging = col.new_note(col.models.by_name("Staging Queue"))
        staging["Payload"] = (
            "#separator:pipe<br>"
            "#notetype column:1<br>"
            "#deck column:2<br>"
            "#tags column:3<br>"
            "#tags:batch1<br>"
            "Basic|Math::Calculus|integral|What is d/dx(x^2)?|2x<br>"
            "Cloze|Physics::Optics|snell|{{c1::n1 sin(theta1)}} = n2 sin(theta2)|Snell's Law<br>"
            "NonExistentType|Math::Algebra|bad|Q|A<br>"
            "Basic|Math::Empty|bad||Missing front"
        )
        col.add_note(staging, 1)

        config = {
            "staging_notetype_name": "Staging Queue",
            "payload_field_name": "Payload",
            "log_field_name": "StatusLog",
            "default_html": True,
        }
        summary = process_staging_notes(col, config)

        self.assertEqual(summary.succeeded, 2)
        self.assertEqual(summary.failed, 2)
        self.assertEqual(len(col.added_notes), 3)  # 1 staging + 2 imported

        # Verify first note went to Basic & Math::Calculus with combined tags
        note1, did1 = col.added_notes[1]
        self.assertEqual(note1.notetype["name"], "Basic")
        self.assertEqual(col.decks.get(did1)["name"], "Math::Calculus")
        self.assertEqual(note1["Front"], "What is d/dx(x^2)?")
        self.assertEqual(note1["Back"], "2x")
        self.assertIn("batch1", note1.tags)
        self.assertIn("integral", note1.tags)

        # Verify second note went to Cloze & Physics::Optics
        note2, did2 = col.added_notes[2]
        self.assertEqual(note2.notetype["name"], "Cloze")
        self.assertEqual(col.decks.get(did2)["name"], "Physics::Optics")
        self.assertEqual(note2["Text"], "{{c1::n1 sin(theta1)}} = n2 sin(theta2)")
        self.assertEqual(note2["Extra"], "Snell's Law")

        # Verify failed records and headers remain in Payload, valid ones stripped
        remaining_plain = field_html_to_plain_text(staging["Payload"])
        self.assertIn("#separator:pipe", remaining_plain)
        self.assertIn("NonExistentType|Math::Algebra|bad|Q|A", remaining_plain)
        self.assertIn("Basic|Math::Empty|bad||Missing front", remaining_plain)
        self.assertNotIn("What is d/dx(x^2)?", remaining_plain)

        # Verify StatusLog was populated
        self.assertIn("Imported: 2 | Failed: 2", staging["StatusLog"])


if __name__ == "__main__":
    unittest.main()
