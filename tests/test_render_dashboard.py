import json, re, unittest
from pathlib import Path
import collector
from render_dashboard import render, js_json, ROOT

class RenderTests(unittest.TestCase):
    def test_preserves_editable_template_and_complete_data(self):
        snapshot=collector.load_snapshot(Path('/nonexistent/snapshot.json'))
        template=(ROOT/'dashboard/template.html').read_text()
        page=render(template,snapshot,'a'*64)
        self.assertEqual(json.loads(re.search(r'^let starter = (.*);$',page,re.M).group(1)),snapshot['articles'])
        edition=json.loads(re.search(r'^let editionCoverage = (.*);$',page,re.M).group(1))
        self.assertEqual(edition['backendManifestHash'],'a'*64)
        self.assertEqual(edition['updatedAt'],snapshot['edition']['updatedAt'])
        self.assertNotIn('A separate hourly sync updates',page)
        self.assertIn('Open latest dashboard',page)
    def test_inline_json_escapes_script_end(self):
        value='</script>\u2028'
        result=js_json(value)
        self.assertNotIn('<',result)
        self.assertEqual(json.loads(result),value)
    def test_missing_marker_rejected(self):
        snapshot=collector.load_snapshot(Path('/nonexistent/snapshot.json'))
        with self.assertRaises(ValueError): render('not the template',snapshot,'a'*64)
