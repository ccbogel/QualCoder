import builtins
import sqlite3
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

builtins._ = getattr(builtins, "_", lambda s: s)  # gettext is normally installed by the app

from qualcoder.ai_llm import AiLLM
from qualcoder.code_tree import CodeTreeController
from qualcoder.select_linked_coded import cancel_link_started_on_deleted_segment, delete_orphan_segment_links, \
    get_linked_segment_keys, restore_segment_links

NOW = "2026-12-25 10:00:00"
SCHEMA = (
    "CREATE TABLE code_name (cid integer primary key, name text, memo text, catid integer, owner text, date text, "
    "color text, supercid integer)",
    "CREATE TABLE code_text (ctid integer primary key, cid integer, fid integer, seltext text, pos0 integer, "
    "pos1 integer, owner text, date text, memo text, avid integer, important integer)",
    "CREATE TABLE code_image (imid integer primary key, id integer, cid integer, owner text, date text)",
    "CREATE TABLE code_av (avid integer primary key, id integer, cid integer, owner text, date text)",
    "CREATE TABLE coded_links (fromtype text, fromid integer, totype text, toid integer, reltype, relstrength real, "
    "memo text, date text, owner text, direction text, unique(fromtype,fromid,totype,toid))",
    "CREATE TABLE project (recently_used_codes text)",
    "CREATE TABLE gr_cdct_text_item (cid integer)",
    "CREATE TABLE gr_cdct_line_item (fromcid integer, tocid integer)",
    "CREATE TABLE gr_free_line_item (fromcid integer, tocid integer)",
)


class TestSegmentLinksOfDeletedCodings(TestCase):
    """ A new coding must not inherit the segment links of a deleted coding whose id it gets. """

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        for sql in SCHEMA:
            self.conn.execute(sql)
        self.app = SimpleNamespace(conn=self.conn, delete_backup=True, project_events=None,
                                   get_code_names=lambda cids: [{'name': "code"}])
        for ctid, cid in ((1, 1), (2, 2)):
            self._add_coding(ctid, cid)
        self.conn.execute("insert into code_image (imid, id, cid, owner, date) values (1, 5, 1, 'coder', ?)", [NOW])
        self._add_link('ctid', 2, 'ctid', 1)
        self._add_link('imid', 1, 'ctid', 1)
        self.conn.commit()

    def _add_coding(self, ctid, cid):
        sql = "insert into code_text (ctid, cid, fid, pos0, pos1, owner, date) values (?,?,1,0,5,'coder',?)"
        return self.conn.execute(sql, [ctid, cid, NOW]).lastrowid

    def _add_link(self, fromtype, fromid, totype, toid):
        self.conn.execute("insert into coded_links (fromtype, fromid, totype, toid, reltype, direction) "
                          "values (?,?,?,?,'explains','forward')", [fromtype, fromid, totype, toid])

    def _links(self):
        return self.conn.execute("select fromtype, fromid, totype, toid from coded_links order by 1, 2").fetchall()

    def test_next_coding_does_not_inherit_the_links_of_a_deleted_code(self):
        tree = SimpleNamespace(app=self.app, codes=[{'cid': 2}], get_branch_cids=lambda cid: [cid],
                               codes_changed=Mock(), on_codes_deleted=None, parent_textEdit=Mock())
        with patch("qualcoder.code_tree.DialogConfirmDelete"):
            CodeTreeController.delete_code(tree, SimpleNamespace(text=lambda column: ("code", "cid:2")[column]))

        self.assertEqual(self._add_coding(None, 1), 2)  # SQLite gives the id of the deleted coding
        self.assertNotIn(('ctid', 2), get_linked_segment_keys(self.app))
        self.assertEqual(self._links(), [('imid', 1, 'ctid', 1)])
        self.assertIn("coded_links", tree.codes_changed.emit.call_args.args[0])

    def test_only_links_without_a_segment_are_deleted(self):
        self._add_link('avid', 9, 'ctid', 1)
        self._add_link('ctid', 1, 'imid', 9)
        self._add_link('ctid', None, 'ctid', 1)
        self._add_link('other', 9, 'ctid', 1)  # Unknown types are kept
        self.conn.commit()

        self.assertEqual(len(delete_orphan_segment_links(self.conn.cursor())), 3)
        self.assertEqual(self._links(), [('ctid', 2, 'ctid', 1), ('imid', 1, 'ctid', 1), ('other', 9, 'ctid', 1)])
        self.conn.rollback()  # It does not commit
        self.assertEqual(len(self._links()), 6)

    def test_project_without_links_table(self):
        self.conn.execute("drop table coded_links")
        self.assertEqual(delete_orphan_segment_links(self.conn.cursor()), [])

    def test_link_started_on_a_deleted_coding_is_cancelled(self):
        self.app.link_coded = {'fromtype': 'ctid', 'fromid': 2}
        cancel_link_started_on_deleted_segment(self.app)
        self.assertEqual(self.app.link_coded, {'fromtype': 'ctid', 'fromid': 2})  # The coding exists

        self.conn.execute("delete from code_text where ctid=2")
        cancel_link_started_on_deleted_segment(self.app)
        self.assertEqual(self.app.link_coded, {'fromtype': None, 'fromid': None})

    def test_deleted_links_can_be_restored_with_the_new_id(self):
        cur = self.conn.cursor()
        cur.execute("delete from code_text where ctid=2")
        links = delete_orphan_segment_links(cur)
        self._add_coding(7, 2)

        self.assertEqual(restore_segment_links(self.app, links, {('ctid', 2): 7}), 1)
        self.assertIn(('ctid', 7, 'ctid', 1), self._links())

    def test_undoing_an_ai_deletion_restores_the_links(self):
        before = self._links()
        cur = self.conn.cursor()
        columns = ("ctid", "cid", "fid", "pos0", "pos1", "owner", "date")
        row = cur.execute(f"select {','.join(columns)} from code_text where ctid=2").fetchone()
        cur.execute("delete from code_text where ctid=2")
        tables = {"code_text": [dict(zip(columns, row))], "coded_links": delete_orphan_segment_links(cur)}
        self.assertNotEqual(self._links(), before)

        llm = AiLLM.__new__(AiLLM)
        llm.app = self.app
        llm._restore_snapshot(cur, {"snapshot": {"tables": tables}})
        self.assertEqual(self._links(), before)
