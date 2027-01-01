import sys,unittest,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from src.ingestion.ocr_correction.text_reconstruction import validate,decode
from src.question_answering.coursework_reconstruction_v1 import suggestions,render_suggestions,PATH
class Tests(unittest.TestCase):
 def test_reconstruction(self):
  self.assertTrue(validate('Read again and disorss','Read again and discuss.'))
  self.assertFalse(validate('His mother (1) ____','His mother (1) cooks'))
  self.assertFalse(validate('1. Read the text.','2. Read the text.'))
  self.assertFalse(validate('Read the text.','Buy something entirely unrelated.'))
 def test_schema(self):
  self.assertEqual(decode(json.dumps(dict(rows=[dict(id=0,decision='KEEP',text='')])),1)[0]['decision'],'KEEP')
  with self.assertRaises(ValueError):decode('{"rows":[]}',1)
 def test_persisted_source_anchor(self):
  from src.data_source import active_root
  root=active_root()
  self.assertIsNotNone(root,'Expected a published revision')
  m=json.loads((root/'manifest.json').read_text(encoding='utf8'));n=0
  for f in m['files']:
   sha=f['sha'];d=json.loads(Path(f['path']).read_text(encoding='utf8'))
   for page in d['pages']:
    for b in page['blocks']:
     r=b.get('learning_text_provenance',{})
     if r.get('status')!='AI_RECONSTRUCTION_UNVERIFIED':continue
     row=dict(graph='urn:alphamini:kb-v3:source:'+sha,content_blocks=[dict(block=b['block_id'],text=b['normalized_text'])])
     self.assertEqual(suggestions(row)[0]['proposal'],r['proposal'])
     self.assertIn('ch\u01b0a x\u00e1c minh', '\n'.join(render_suggestions(row)))
     row['content_blocks'][0]['text']+='x';self.assertFalse(suggestions(row));n+=1
  self.assertGreater(n,0)
if __name__=='__main__':unittest.main()
