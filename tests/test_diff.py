import copy,json,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/".claude/skills/api-contract-diff/scripts/diff.py"
def doc():return {"openapi":"3.0.3","info":{"title":"test","version":"1"},"paths":{"/items":{"get":{"responses":{"200":{"description":"ok","content":{"application/json":{"schema":{"type":"object","properties":{"id":{"type":"string"}},"required":["id"]}}}}},"parameters":[{"in":"query","name":"sort","required":False,"schema":{"type":"string","enum":["new","old"]}}]}}}}
class TestCLI(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def runcli(self,a,b,*args):
        p=self.root/"baseline.json";q=self.root/"candidate.json"
        p.write_text(a if isinstance(a,str) else json.dumps(a));q.write_text(b if isinstance(b,str) else json.dumps(b))
        return subprocess.run([sys.executable,str(SCRIPT),str(p),str(q),*args],text=True,capture_output=True)
    def get(self,d):return d["paths"]["/items"]["get"]
    def assertcode(self,a,b,rc,code=None):
        r=self.runcli(a,b);self.assertEqual(r.returncode,rc,r.stderr)
        if rc!=2:
            j=json.loads(r.stdout);self.assertFalse(j["compatibility_proven"])
            if code:self.assertIn(code,{f["code"] for f in j["findings"]})
            return j
        self.assertEqual(r.stdout,"")
    def test_identical(self):self.assertcode(doc(),doc(),0)
    def test_added_endpoint(self):
        a=doc();b=doc();b["paths"]["/new"]=copy.deepcopy(b["paths"]["/items"]);j=self.assertcode(a,b,0);self.assertEqual(j["added_operations"],1)
    def test_removed_operation(self):
        b=doc();b["paths"]["/items"]={};self.assertcode(doc(),b,1,"operation_removed")
    def test_required_parameter_added(self):
        b=doc();self.get(b)["parameters"].append({"name":"q","in":"query","required":True});self.assertcode(doc(),b,1,"required_parameter_added")
    def test_parameter_became_required(self):
        b=doc();self.get(b)["parameters"][0]["required"]=True;self.assertcode(doc(),b,1,"parameter_became_required")
    def test_parameter_override(self):
        a=doc();b=doc();b["paths"]["/items"]["parameters"]=[{"name":"sort","in":"query","required":True,"schema":{"type":"string"}}];self.assertcode(a,b,0)
    def test_narrow_enum(self):
        b=doc();self.get(b)["parameters"][0]["schema"]["enum"]=["new"];self.assertcode(doc(),b,1,"input_enum_narrowed_or_restricted")
    def test_request_body_required(self):
        b=doc();self.get(b)["requestBody"]={"required":True,"content":{"application/json":{}}};self.assertcode(doc(),b,1,"request_body_became_required")
    def test_nested_property_required(self):
        a=doc();body={"content":{"application/json":{"schema":{"type":"object","properties":{"user":{"type":"object","properties":{"id":{"type":"string"}}}}}}}};self.get(a)["requestBody"]=body;b=copy.deepcopy(a);self.get(b)["requestBody"]["content"]["application/json"]["schema"]["properties"]["user"]["required"]=["id"];self.assertcode(a,b,1,"required_input_property_added")
    def test_response_status_removed(self):
        b=doc();self.get(b)["responses"]={"201":{"description":"created"}};self.assertcode(doc(),b,1,"response_status_removed")
    def test_response_media_removed(self):
        b=doc();self.get(b)["responses"]["200"]["content"]={};self.assertcode(doc(),b,1,"media_type_removed")
    def test_output_required_property_removed(self):
        b=doc();s=self.get(b)["responses"]["200"]["content"]["application/json"]["schema"];s.pop("required");s["properties"]={};self.assertcode(doc(),b,1,"schema_property_removed")
    def test_review_only(self):
        b=doc();self.get(b)["responses"]["204"]={"description":"empty"};self.assertcode(doc(),b,3,"response_status_added")
    def test_output_enum_widening(self):
        a=doc();s=self.get(a)["responses"]["200"]["content"]["application/json"]["schema"]["properties"]["id"];s["enum"]=["a"];b=copy.deepcopy(a);self.get(b)["responses"]["200"]["content"]["application/json"]["schema"]["properties"]["id"]["enum"]=["a","b"];self.assertcode(a,b,3,"output_enum_widened_or_unrestricted")
    def test_deterministic(self):
        b=doc();self.get(b)["parameters"][0]["required"]=True;r=self.runcli(doc(),b);r2=self.runcli(doc(),b);self.assertEqual(r.stdout,r2.stdout);self.assertEqual(r.returncode,1)
    def test_duplicate_json(self):
        self.assertcode(doc(),'{"openapi":"3.0.3","paths":{},"paths":{}}',2)
    def test_nonfinite(self):
        for v in ("NaN","Infinity","1e9999"):self.assertcode(doc(),'{"openapi":"3.0.3","paths":{},"x":'+v+'}',2)
    def test_ref(self):
        b=doc();b["components"]={"schemas":{"x":{"$ref":"https://example.invalid/file.json"}}};self.assertcode(doc(),b,2)
    def test_bad_structure(self):
        b=doc();self.get(b)["parameters"]="bad";self.assertcode(doc(),b,2)
    def test_duplicate_parameter(self):
        b=doc();self.get(b)["parameters"]*=2;self.assertcode(doc(),b,2)
    def test_no_overwrite(self):
        p=self.root/"report.json";p.write_text("keep");r=self.runcli(doc(),doc(),"--output",str(p));self.assertEqual(r.returncode,2);self.assertEqual(p.read_text(),"keep")
    def test_output_new(self):
        p=self.root/"report.json";r=self.runcli(doc(),doc(),"--output",str(p));self.assertEqual(r.returncode,0);self.assertFalse(json.loads(p.read_text())["compatibility_proven"])
    def test_no_raw_enum_values_in_report(self):
        a=doc();b=doc();self.get(b)["parameters"][0]["schema"]["enum"]=["secret-value"];r=self.runcli(a,b);self.assertNotIn("secret-value",r.stdout);self.assertEqual(r.returncode,1)
    def test_skill_frontmatter(self):
        p=SCRIPT.parent.parent/"SKILL.md";f=p.read_text().split("---",2)[1]
        self.assertIn("name: api-contract-diff",f);self.assertIn("disable-model-invocation: true",f)
if __name__=="__main__":unittest.main()
