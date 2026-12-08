"""Exercise the normal HTTP entry points and real stores. No calls to the SVRS portal."""
import hashlib
import io
import json
import os
import re
import sqlite3
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from app import intake, nfce_download_exports as exports, nfce_download_monitor as monitor, nfce_download_policy as policy
from app.core import digest
from app.migration_nfce_downloads import migrate
from app.nfce_downloads import strict_xml
from tests import test_core as fixtures
from tests.test_document_preview import synthetic_xml
from tests.test_postgres_operational import PostgresFixture


class BatchTests(unittest.TestCase):
    create_company, activate, scope = fixtures.CoreApiTests.create_company, fixtures.CoreApiTests.activate, fixtures.CoreApiTests.scope
    tearDown = fixtures.CoreApiTests.tearDown
    period = "2026-01"
    worker = "a"*32

    def setUp(self):
        fixtures.CoreApiTests.setUp(self)
        self.cid=self.a["id"]; self.est=self.a["tax_id"]; self.db=self.core.db
        with self.db.transaction() as c: c.execute("UPDATE companies SET state='BA' WHERE id=?",(self.cid,))
        self.path=self.scope("/fiscal-sources/svrs-batches")
        self.base="/integrations/v1/monitor"
        self.cred,self.h=self.station()
        # The HTTP fixture remains independent of per-station browser validation.
        patcher=patch.object(policy,"VERIFIED_ENGINES",frozenset({"http"}));patcher.start();self.addCleanup(patcher.stop)

    def station(self):
        r=self.client.post(self.scope("/integrations/monitor"),json={"name":"Estação sintética","policy":{
            "mode":"local","services":[],"science":False,"nfce_ba_svrs":{"enabled":True}}})
        self.assertEqual(201,r.status_code,r.text)
        cred=r.json()["id"]; h={"Authorization":"Bearer "+r.json()["token"]}
        r=self.client.post(self.base+"/capabilities",headers=h,json={"protocol_version":1,"monitor_version":"test","platform":"windows",
            "worker_instance_id":self.worker,"capabilities":["nfce_ba_svrs_v1","svrs_http_v1"],"health":{"certificate":"ready",
            "interactive_session":False,"webview2_runtime":"not_required","pending_bytes":0,"free_disk_bytes":1000000000}})
        self.assertEqual(200,r.status_code,r.text)
        return cred,h

    def key(self,n):
        base="292601"+self.est+"65001"+str(n).zfill(18)
        rem=sum((ord(c)-48)*(i%8+2) for i,c in enumerate(reversed(base)))%11
        return base+str(11-rem if rem>1 else 0)

    def xml(self,key):
        raw=synthetic_xml("auditor_nfce",self.est).replace(b"<tpAmb>2",b"<tpAmb>1")
        return raw.replace(re.search(rb'Id="NFe([^"]+)"',raw)[1],key.encode())

    def add_keys(self,keys):
        r=self.client.post(self.scope("/fiscal-sources/svrs-keys"),json=dict(period=self.period,source="txt",text="\n".join(keys)))
        self.assertEqual(200,r.status_code,r.text)

    def batch(self,keys=None,nonce="batch1",install=None):
        return self.client.post(self.path,headers={"Idempotency-Key":"nfce-test-batch-"+nonce},json=dict(period=self.period,establishment=self.est,
            installation_id=install or self.cred,environment="production",selection={"mode":"keys","keys":keys} if keys else {"mode":"all_pending"}))

    def claim(self,h=None,**extra):
        return self.client.post(self.base+"/nfce-tasks/claim",headers=h or self.h,
                                json=dict(protocol_version=1,worker_instance_id=self.worker,**extra))

    def mutation(self,path,body,nonce=None):
        return self.client.post(path,headers={"Idempotency-Key":nonce or digest([path,body])},json=body)

    def reserve(self):
        rsp=self.claim()
        self.assertEqual(200,rsp.status_code,rsp.text)
        g=rsp.json()["task"]
        return g,dict(self.h,**{"X-Escriture-Task-Id":g["task"]["id"],"X-Escriture-Lease-Generation":str(g["lease"]["generation"]),
               "X-Escriture-Lease-Token":g["lease"]["token"]})

    def send(self,raw,h):
        return self.client.post(self.base+"/files?filename=synthetic.xml",headers=h,content=raw)

    def browser_station(self, fingerprint="b"*64):
        info = {"protocol_version":1, "monitor_version":"1.4.0", "platform":"windows", "worker_instance_id":self.worker,
                "capabilities":["nfce_ba_svrs_v1","svrs_browser_v1"], "health":{"certificate":"ready",
                "certificate_sha256":fingerprint, "interactive_session":True, "webview2_runtime":"ready",
                "pending_bytes":0, "free_disk_bytes":1000000000}}
        res = self.client.post(self.base+"/capabilities", headers=self.h, json=info)
        self.assertEqual(200,res.status_code,res.text)
        return res.json()["nfce_ba_svrs"]

    def probe(self):
        res=self.client.post(self.base+"/nfce-validation/claim", headers=self.h, json={"worker_instance_id":self.worker})
        self.assertEqual(200,res.status_code,res.text)
        return res.json()["probe"]

    def proof_file(self, probe, raw, token=None):
        return self.client.post(self.base+"/nfce-validation/original", content=raw,
            headers={**self.h, "X-Escriture-Worker":self.worker, "X-Escriture-Validation":token or probe["token"]})

    def test_browser_first_batch_checks_two_files_then_archives_without_posting(self):
        import time
        clock=int(time.time())
        key=self.key(71)
        self.assertIsNone(self.browser_station()["engine"])
        self.assertIsNone(self.probe())
        self.add_keys([key]); self.batch([key])
        self.assertEqual(409,self.claim().status_code)
        sample=self.probe()
        self.assertIsNone(self.probe())
        self.assertEqual(key,sample["key"])
        raw=self.xml(key)
        self.assertEqual(409,self.proof_file(sample,raw,"incorrect").status_code)
        self.assertFalse(self.proof_file(sample,raw).json()["verified"])
        self.assertEqual(409,self.proof_file(sample,raw).status_code)
        self.assertIsNone(self.probe())
        with patch("app.nfce_browser_validation.time.time",return_value=clock+15):
            second=self.probe()
            self.assertNotEqual(sample["token"],second["token"])
            self.assertTrue(self.proof_file(second,raw).json()["verified"])
        with self.db.read() as c:
            self.assertIsNone(c.execute("SELECT protocol FROM intake_batches WHERE company_id=?",(self.cid,)).fetchone())
        self.assertEqual("browser",self.browser_station()["engine"])
        grant,headers=self.reserve()
        self.assertEqual("browser",grant["policy"]["engine"])
        self.assertEqual(202,self.send(raw,headers).status_code)
        while intake.process(self.db): pass
        monitor.recover(self.db)
        with self.db.read() as c:
            row=c.execute("SELECT state,sha FROM nfce_download_tasks WHERE id=?",(grant["task"]["id"],)).fetchone()
            self.assertEqual(("available", digest(raw)), (row["state"],row["sha"]))
            self.assertEqual("nfce_ba_svrs",c.execute("SELECT channel FROM intake_batches WHERE company_id=?",(self.cid,)).fetchone()[0])
        self.assertIsNone(self.browser_station("c"*64)["engine"])

    def test_browser_validation_blocks_wrong_original_and_honors_pause(self):
        key=self.key(72)
        self.browser_station(); self.add_keys([key]); b=self.batch([key]).json()["batch"]
        p=self.probe()
        bad=self.proof_file(p,self.xml(self.key(73))).json()
        self.assertFalse(bad["verified"])
        self.assertEqual("nfce_invalid_original",bad["error"])
        self.assertIsNone(self.probe()); self.assertEqual(409,self.claim().status_code)
        with self.db.read() as c:
            self.assertTrue(policy.installation(c,self.cid,self.est,self.cred)["validation_blocked"])
        import time
        with patch("app.nfce_browser_validation.time.time",return_value=int(time.time())+20):
            b=self.mutation(self.path+"/"+b["id"]+"/actions",dict(action="resume",version=b["version"])).json()
            p=self.probe()
            self.mutation(self.path+"/"+b["id"]+"/actions",dict(action="pause",version=b["version"]))
            self.assertEqual(409,self.proof_file(p,self.xml(key)).status_code)

    def test_browser_uses_archived_independent_reference_and_rejects_altered_bytes(self):
        target,known=self.key(74),self.key(75)
        self.browser_station()
        self.assertEqual(202,self.send(self.xml(known),self.h).status_code)
        while intake.process(self.db): pass
        self.add_keys([target]); self.batch([target])
        proof=self.probe()
        self.assertEqual(known,proof["key"])
        self.assertEqual("nfce_invalid_original",self.proof_file(proof,self.xml(known)+b" ").json()["error"])
        self.assertIsNone(self.browser_station()["engine"])

    def test_new_batch_recovers_after_cancel_and_respects_retry_after(self):
        import time
        clock=int(time.time())
        first,second=self.key(76),self.key(77)
        self.browser_station()
        self.add_keys([first,second])
        old=self.batch([first]).json()["batch"]
        sample=self.probe()
        report={"worker_instance_id":self.worker,"token":sample["token"],
                "code":"nfce_portal_rate_limited","retry_after_seconds":180}
        backoff=self.client.post(self.base+"/nfce-validation/report",headers=self.h,json=report)
        self.assertEqual(200,backoff.status_code,backoff.text)
        self.assertGreaterEqual(backoff.json()["next_at"],clock+180)
        with patch("app.nfce_browser_validation.time.time",return_value=clock+30):
            self.assertIsNone(self.probe())
        with patch("app.nfce_browser_validation.time.time",return_value=clock+181):
            sample=self.probe()
            self.proof_file(sample,self.xml(second))
            self.mutation(self.path+"/"+old["id"]+"/actions",dict(action="cancel",version=old["version"]))
            self.batch([second],nonce="new")
        with patch("app.nfce_browser_validation.time.time",return_value=clock+210):
            self.assertEqual(second,self.probe()["key"])

    def test_shared_snapshot_cas_concurrent_claim_pause_cancel(self):
        keys=[self.key(n) for n in range(13)]; self.add_keys(keys)
        a=self.batch().json()["batch"]
        self.assertEqual(13,a["counts"]["total"])
        self.assertEqual(200,self.batch().status_code)
        self.assertEqual(409,self.batch(keys[:1]).status_code)
        other,oh=self.station()
        shared=self.batch(keys[:1],"other",other).json()
        self.assertEqual(1,shared["shared_tasks"])
        item=self.client.get(self.path+"/"+shared["batch"]["id"]+"/items").json()["items"][0]
        self.assertEqual((self.cred,other),(item["effective_installation_id"],item["requested_installation_id"]))
        self.assertIsNone(self.claim(oh).json()["task"])
        def change(b,act,**extra):
            return self.mutation(self.path+"/"+b["id"]+"/actions",dict(action=act,version=b["version"],**extra))
        self.assertEqual(409,change(a,"reassign",installation_id=other).status_code)
        paused=change(a,"pause").json()
        self.assertEqual(paused, change(a,"pause").json())
        self.assertEqual(409,change(a,"resume").status_code)
        barrier=threading.Barrier(2)
        def concurrent(_):
            barrier.wait()
            return self.claim().json()["task"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            grants=[g for g in pool.map(concurrent,range(2)) if g]
        self.assertEqual(1,len(grants))
        self.assertEqual(keys[0],grants[0]["task"]["access_key"])
        change(shared["batch"],"cancel")
        self.assertEqual(200,change(paused,"resume").status_code)
        self.assertEqual(1,self.client.get(self.path+"/"+shared["batch"]["id"]).json()["counts"]["canceled"])

    def test_processing_replay_file_collision_both_orders_and_export(self):
        from app import reception_posting
        from unittest.mock import Mock
        # The actual posting routine runs for standard. Its invocation is monitored for both channels.
        rule = dict(direction="outgoing", cfop="5102", classification="00",
                    treatment=dict(code="SYNTHETIC", book_mode="other_excluding_ipi", valid_from="2026-01-01",
                                   source="Regra sintética", responsible="Teste"))
        saved = self.client.put(self.scope("/reception/nfe_distribution/bookkeeping-settings"),
                                json=dict(enabled=False, version=0, client_enabled=True, rules=[rule]))
        self.assertEqual(200, saved.status_code, saved.text)
        enqueue=Mock(wraps=reception_posting.enqueue_client)
        with patch.object(reception_posting,"enqueue_client",enqueue):
            for n in (0,1):
                key=self.key(n+1); self.add_keys([key])
                b=self.batch([key],str(n)).json()["batch"]; g,h=self.reserve()
                raw=self.xml(key); sha=hashlib.sha256(raw).hexdigest()
                if n:
                    standard=self.send(raw,self.h).json()["protocol"]
                before=enqueue.call_count
                r=self.send(raw,h); self.assertEqual(202,r.status_code,r.text); rec=r.json()["protocol"]
                de=self.client.get(self.path+"/"+b["id"]).json();self.assertEqual(1,de["counts"]["pending"])
                if not n:
                    self.assertTrue(intake.process(self.db))
                    self.assertEqual(before,enqueue.call_count)
                    standard=self.send(raw,self.h).json()["protocol"]
                self.assertNotEqual(standard,rec)
                while intake.process(self.db): pass
                monitor.recover(self.db)
                done=self.client.get(self.path+"/"+b["id"]).json();self.assertEqual(1,done["counts"]["available"],done)
                self.assertEqual(before+1,enqueue.call_count)
                with self.db.read() as conn:
                    pending = lambda protocol: reception_posting.row(conn, self.cid, reception_posting.PENDING,
                                                                     reception_posting.client_reference(protocol, 1))
                    self.assertIsNone(pending(rec))
                    self.assertIsNotNone(pending(standard))
                    self.assertEqual(2,conn.execute("SELECT count(*) FROM intake_batches WHERE sha=?",(sha,)).fetchone()[0])
                    self.assertEqual(1,conn.execute("SELECT count(*) FROM rtc_files WHERE hash=? AND company_id=?",(sha,self.cid)).fetchone()[0])
                self.assertEqual(202,self.send(raw,h).status_code)
                self.assertEqual(409,self.send(raw+b" ",h).status_code)
                version=done["version"]
                export=self.mutation(self.path+"/"+b["id"]+"/exports",{"batch_version":version,"include_manifest":True})
                self.assertEqual(202,export.status_code,export.text)
                again = self.mutation(self.path+"/"+b["id"]+"/exports", {"batch_version":version,"include_manifest":True})
                self.assertEqual(export.json()["id"], again.json()["id"])
                direct = self.path + "/" + b["id"] + "/items/" + g["task"]["id"] + "/original"
                self.assertEqual(raw, self.client.get(direct).content)
                self.assertTrue(exports.build_one(self.db))
                link=self.path+"/"+b["id"]+"/exports/"+export.json()["id"]
                self.assertEqual("ready",self.client.get(link).json()["state"])
                with ZipFile(io.BytesIO(self.client.get(link+"/parts/1").content)) as z:
                    self.assertEqual(raw,z.read(key+".xml"))
                    manifest=json.loads(z.read("manifesto.json"));self.assertEqual(sha,manifest["entries"][0]["sha256"])
                    self.assertEqual("nfce_ba_svrs",manifest["entries"][0]["operational_channel"])
                self.assertEqual(1,self.batch([key],"existing"+str(n)).json()["already_available"])
                self.assertEqual(200,self.client.get(self.path+"/"+b["id"]+"/manifest?format=csv").status_code)

    def test_lease_isolation_invalid_data_policy_and_receipt_recovery(self):
        key=self.key(4); self.add_keys([key]); self.batch([key]); g,h=self.reserve(); tid=g["task"]["id"]; raw=self.xml(key)
        for content in (raw.replace(b"<tpAmb>1",b"<tpAmb>2"),b"<html>erro</html>",raw.replace(b"2026-01-15",b"2026-02-15"),
                        b'<!DOCTYPE foo [<!ENTITY a "x">]><x>&a;</x>',raw.replace(b"nfeProc",b"resNFe")):
            self.assertEqual(422,self.send(content,h).status_code)
        for name in ("X-Escriture-Task-Id","X-Escriture-Lease-Generation","X-Escriture-Lease-Token"):
            self.assertEqual(422,self.send(raw,{k:v for k,v in h.items() if k!=name}).status_code)
        _,oh=self.station()
        self.assertIn(self.send(raw,h|oh).status_code,(403,404,409))
        with self.db.transaction() as conn: conn.execute("UPDATE nfce_download_tasks SET expires=0 WHERE id=?",(tid,))
        self.assertEqual(409,self.send(raw,h).status_code)
        replacement=self.claim(resume_task_id=tid).json()["task"]
        self.assertGreater(replacement["lease"]["generation"],g["lease"]["generation"])
        self.assertEqual(409,self.send(raw,h).status_code)
        h["X-Escriture-Lease-Generation"]=str(replacement["lease"]["generation"]);h["X-Escriture-Lease-Token"]=replacement["lease"]["token"]
        accepted=self.send(raw,h).json()["protocol"]
        payload={"version":1,"policy":{"mode":"local","services":[],"science":False,"nfce_ba_svrs":{"enabled":False}}}
        self.assertEqual(200,self.client.post(self.scope("/integrations/monitor/")+self.cred+"/settings",json=payload).status_code)
        self.assertEqual(accepted,self.send(raw,h).json()["protocol"])
        self.assertEqual(409,self.claim().status_code)
        while intake.process(self.db):pass
        monitor.recover(self.db)
        self.assertEqual(200,self.client.get(self.base+"/receipts/"+accepted,headers=self.h).status_code)
        self.client.post(self.scope("/integrations/monitor/")+self.cred+"/revoke",json={})
        self.assertEqual(401,self.send(raw,h).status_code)

    def test_key_selection_and_deferred_original_validation(self):
        key=self.key(5)
        path=self.scope("/fiscal-sources/svrs-keys")
        foreign=key.replace(self.est,self.b["tax_id"])
        text="\ufeff"+key+"; "+key+"\r\n"+foreign+",INVALIDA\r\n"
        r=self.client.post(path,json=dict(period=self.period,source="txt",text=text))
        self.assertEqual((1,1,2),(r.json()["added"],r.json()["duplicates"],r.json()["invalid_count"]))
        r=self.client.post(path,json=dict(period=self.period,source="txt",text="INV\n"*60))
        self.assertEqual((60,50),(r.json()["invalid_count"],len(r.json()["errors"])))
        self.assertEqual(413,self.client.post(path,json=dict(period=self.period,source="txt",text="x"*1048577)).status_code)
        self.assertEqual(422,self.batch([key,foreign],"wrong unit").status_code)
        self.assertEqual(0,len(self.client.get(self.path+"?period="+self.period).json()["items"]))
        raw=self.xml(key)
        for bad in (raw.replace(b"nfeProc",b"retConsSitNFe"),b'{"fiscal":true}',raw[:60],
                    b"<nfeProc>"+b"<x>"*160+b"</x>"*160+b"</nfeProc>",raw.replace(b"<cStat>100",b"<cStat>101"),
                    raw.replace(b"<mod>65",b"<mod>55"),raw.replace(b"<chNFe>"+key.encode(),b"<chNFe>"+self.key(6).encode())):
            self.assertFalse(strict_xml(bad,key,self.period))
        self.assertTrue(strict_xml(raw,key,self.period))
        self.assertFalse(strict_xml(raw,key,"2025-01"))
        self.assertEqual(422,self.client.post(self.path,json={}).status_code)

    def test_page_and_selection_limits_do_not_truncate(self):
        keys=[self.key(n) for n in range(10001)]
        self.add_keys(keys[:10000])
        explicit=self.batch(keys[:1000],"thousand selection")
        self.assertEqual(201,explicit.status_code,explicit.text[:200])
        self.assertEqual(422,self.batch(keys[:1001],"too many explicit").status_code)
        path=self.path+"/"+explicit.json()["batch"]["id"]+"/items"
        first=self.client.get(path,params={"limit":100}).json()
        self.assertEqual(100,len(first["items"]))
        self.assertEqual(422,self.client.get(path,params={"limit":101}).status_code)
        second=self.client.get(path,params={"limit":100,"cursor":first["next_cursor"]}).json()
        self.assertNotEqual(first["items"][0]["task"]["id"],second["items"][0]["task"]["id"])
        all_rows=self.batch(nonce="ten thousand pending")
        self.assertEqual(201,all_rows.status_code,all_rows.text[:200])
        self.assertEqual(10000,all_rows.json()["batch"]["counts"]["total"])
        self.add_keys([keys[-1]])
        self.assertEqual(422,self.batch(nonce="too many pending").status_code)
        frozen=self.client.get(self.path+"/"+all_rows.json()["batch"]["id"]).json()
        self.assertEqual(10000,frozen["counts"]["total"])

    def test_batch_export_parts_and_archive_race(self):
        keys=[self.key(10),self.key(11)]
        self.add_keys(keys)
        batch=self.batch(keys).json()["batch"]
        raw={key:self.xml(key) for key in keys}
        for key in keys: self.assertEqual(202,self.send(raw[key],self.h).status_code)
        while intake.process(self.db): pass
        self.assertIsNone(self.claim().json()["task"])
        url=self.path+"/"+batch["id"]
        finished=self.client.get(url).json()
        self.assertEqual(2,finished["counts"]["already_available"])
        changed=raw[keys[0]]+b" "
        self.assertEqual(202,self.send(changed,self.h).status_code)
        while intake.process(self.db): pass
        duplicate=self.batch([keys[0]],"versioned snapshot").json()["batch"]
        manifest=self.client.get(self.path+"/"+duplicate["id"]+"/manifest").json()["entries"][0]
        self.assertIn("hashes diferentes",manifest["reason"])
        with self.db.read() as conn:
            self.assertEqual(2,conn.execute("SELECT COUNT(*) FROM rtc_files WHERE company_id=? AND hash IN (?,?)",
                                           (self.cid,digest(raw[keys[0]]),digest(changed))).fetchone()[0])
        export=self.mutation(url+"/exports",dict(batch_version=finished["version"],include_manifest=True)).json()
        with patch.object(exports,"MAX_FILES",1): self.assertTrue(exports.build_one(self.db))
        link=url+"/exports/"+export["id"]
        parts=self.client.get(link).json()["parts"]
        self.assertEqual(2,len(parts))
        for part,key in zip(parts,sorted(keys)):
            data=self.client.get(link+"/parts/"+str(part["part"])).content
            self.assertEqual(part["sha256"],digest(data))
            with ZipFile(io.BytesIO(data)) as archive:
                self.assertEqual(raw[key],archive.read(key+".xml"))
                self.assertEqual(2,len(json.loads(archive.read("manifesto.json"))["entries"]))
        with self.db.transaction() as conn:
            conn.execute("UPDATE nfce_download_exports SET expires=0 WHERE id=?", (export["id"],))
        exports.cleanup(self.db)
        self.assertFalse((exports.directory(self.db)/export["id"]).exists())
        self.assertEqual(410,self.client.get(link+"/parts/1").status_code)

    def test_revoke_permissions_after_reservation_and_export(self):
        key=self.key(8)
        self.add_keys([key])
        batch=self.batch([key]).json()["batch"]
        g,headers=self.reserve()
        scope=self.path+"/"+batch["id"]
        export=self.mutation(scope+"/exports",dict(batch_version=batch["version"],include_manifest=True)).json()
        self.assertTrue(exports.build_one(self.db))
        self.activate(self.b["id"])
        self.assertIn(self.client.get(scope).status_code,(403,404,409))
        self.activate(self.a["id"])
        with self.db.transaction() as conn:
            uid=conn.execute("SELECT id FROM users WHERE username='teste'").fetchone()[0]
            conn.execute("UPDATE users SET role='custom' WHERE id=?",(uid,))
            conn.execute("INSERT INTO user_company_access(user_id,company_id,effect) VALUES(?,?,'allow') ON CONFLICT DO NOTHING",(uid,self.cid))
            for act in ("read","import"):
                conn.execute("INSERT INTO user_permissions(user_id,company_id,routine,action,effect) VALUES(?,?,'fiscal.imports',?,'allow')",
                             (uid,self.cid,act))
        self.assertEqual(200,self.client.get(scope).status_code)
        for tail in ("/manifest", "/exports/"+export["id"], "/exports/"+export["id"]+"/parts/1",
                     "/items/"+g["task"]["id"]+"/original"):
            self.assertEqual(403,self.client.get(scope+tail).status_code)
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM user_permissions WHERE user_id=? AND company_id=? AND action='import'",(uid,self.cid))
        self.assertEqual(403,self.send(self.xml(key),headers).status_code)
        self.assertEqual(403,self.claim().status_code)

    def test_concurrent_deliveries_and_recovery_with_changed_bytes(self):
        key=self.key(9); self.add_keys([key]); batch=self.batch([key]).json()["batch"]; g,h=self.reserve()
        raw=self.xml(key); sha=digest(raw); path=self.base+"/nfce-tasks/"+g["task"]["id"]+"/report"
        proof={k:g["lease"][k] for k in ("token","generation")}
        downloaded=dict(lease=proof,worker_instance_id=self.worker,state="downloaded",byte_count=len(raw),xml_sha256=sha,engine="http")
        self.assertEqual(200,self.client.post(path,headers=self.h,json=downloaded).status_code)
        self.assertEqual(409,self.send(raw+b" ",h).status_code)
        barrier=threading.Barrier(3)
        def send(headers):
            barrier.wait()
            r=self.send(raw,headers)
            self.assertEqual(202,r.status_code,r.text)
            return r.json()["protocol"]
        with ThreadPoolExecutor(max_workers=3) as pool:
            svrs,replay,legacy=pool.map(send,(h,h,self.h))
        self.assertEqual(svrs,replay); self.assertNotEqual(svrs,legacy)
        wrong=dict(lease=proof,worker_instance_id=self.worker,state="receipt_observed",protocol=legacy,xml_sha256=sha)
        self.assertEqual(409,self.client.post(path,headers=self.h,json=wrong).status_code)
        while intake.process(self.db): pass
        monitor.recover(self.db)
        original=self.path+"/"+batch["id"]+"/items/"+g["task"]["id"]+"/original"
        with self.db.transaction() as conn:
            conn.execute("UPDATE rtc_files SET raw=? WHERE company_id=? AND hash=?",(raw+b" ",self.cid,sha))
        self.assertEqual(409,self.client.get(original).status_code)

    def test_backoff_retry_and_production_gate(self):
        keys=[self.key(3),self.key(4)];self.add_keys(keys); b=self.batch(keys).json()["batch"]
        with patch.object(policy,"VERIFIED_ENGINES",frozenset()):
            self.assertEqual(409,self.claim().status_code)
        g,_=self.reserve();t=g["task"];proof={k:g["lease"][k] for k in ("generation","token")}
        payload=dict(worker_instance_id=self.worker,lease=proof)
        def event(state,**f):
            return self.client.post(self.base+"/nfce-tasks/"+t["id"]+"/report",headers=self.h,json=payload|dict(state=state,**f))
        self.assertEqual(422,event("available").status_code)
        r=event("waiting_retry",failure={"code":"nfce_portal_rate_limited","retry_after_seconds":86400,"detail":"redact-me"})
        self.assertEqual(200,r.status_code,r.text); self.assertNotIn("redact-me",r.text)
        self.assertIsNotNone(r.json()["task"]["next_attempt_at"])
        g,_=self.reserve();t=g["task"];payload["lease"]={k:g["lease"][k] for k in ("generation","token")}
        event("not_found",failure={"code":"nfce_not_found","detail":""})
        url=self.path+"/"+b["id"]; b=self.client.get(url).json()
        self.assertEqual(1,b["counts"]["failed"])
        self.assertEqual(409,self.mutation(url+"/actions",dict(action="retry_failed",version=b["version"],task_ids=["0"*32])).status_code)
        self.assertEqual(200,self.mutation(url+"/actions",dict(action="retry_failed",version=b["version"],task_ids=[t["id"]])).status_code)


@unittest.skipUnless(os.getenv("ESCRITURA_POSTGRES_TEST_DSN"),"PostgreSQL descartável necessário.")
class PostgresBatchTests(PostgresFixture,BatchTests):
    def test_backup_and_restore_both_channels(self):
        from app.postgres_transfer import capture, restore_new
        key=self.key(20)
        self.add_keys([key]); self.batch([key]); _,headers=self.reserve()
        raw=self.xml(key)
        protocols=[self.send(raw,h).json()["protocol"] for h in (headers,self.h)]
        while intake.process(self.db): pass
        monitor.recover(self.db)
        backup=Path(self.tmp.name)/"nfce-both.backup"
        summary=capture(self.db,backup)
        self.assertEqual(2,summary["tables"]["intake_batches"]["count"])
        self.assertEqual(2,len(set(protocols)))
        self.assertEqual("verified",restore_new(self.db,backup,verify_only=True)["status"])


class SQLiteChannelMigration(unittest.TestCase):
    def test_legacy_children_bytes_and_rollback(self):
        with TemporaryDirectory() as folder:
            with sqlite3.connect(Path(folder)/"previous.db",isolation_level=None) as c:
                c.execute("PRAGMA foreign_keys=ON")
                previous=intake.DDL.replace(" channel TEXT NOT NULL DEFAULT 'standard' CHECK(channel IN ('standard','nfce_ba_svrs')),","").replace("env,channel,sha","env,sha")
                c.executescript("CREATE TABLE companies(id integer primary key);INSERT INTO companies VALUES(1);"+previous.split("CREATE TABLE IF NOT EXISTS intake_models")[0])
                c.execute("""INSERT INTO intake_batches(protocol,company_id,credential,establishment,env,origin,created,sha,raw,filename,state)
                    VALUES('r',1,'c','u','documental','Agente','d','old',?,'old.xml','concluido')""",(b"original",))
                c.execute("INSERT INTO intake_files VALUES('r',1,'x','old',?,'nfeProc','4.00','disponivel','','2026-01','k')",(b"original",))
                with patch("app.migration_nfce_downloads.DDL","SELECT * FROM erro_de_teste;"):
                    with self.assertRaises(sqlite3.OperationalError): migrate(c)
                self.assertNotIn("channel",[r[1] for r in c.execute("PRAGMA table_info(intake_batches)")])
                migrate(c);migrate(c)
                self.assertEqual(("standard",b"original"),c.execute("SELECT channel,raw FROM intake_batches").fetchone())
                self.assertEqual(b"original",c.execute("SELECT raw FROM intake_files").fetchone()[0])
                self.assertEqual([],c.execute("PRAGMA foreign_key_check").fetchall())
