from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from fastapi.testclient import TestClient
from PIL import Image
from app.api import create_app
from app.installation_identity import BASE, branded_html

PUB='/api/installation-identity'
ADMIN='/api/system/installation-identity'
PW='Senha-ficticia-123!'


class InstallationIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(self.tmp.name)
        self.admin = TestClient(self.app)
        user = self.admin.post('/api/setup',json={'username':'demo-admin','password':PW})
        self.assertEqual(user.status_code,200,user.text)
        self.admin.headers['X-CSRF-Token'] = user.json()['csrf_token']
        self.guest = TestClient(self.app)

    def tearDown(self):
        self.admin.close()
        self.guest.close()
        self.tmp.cleanup()

    def settings(self, **changes):
        return BASE | changes

    def test_public_defaults_remove_fixed_office_and_require_admin_csrf(self):
        result=self.guest.get(PUB)
        self.assertEqual(result.json()['display_name'],'Escriture')
        self.assertEqual(result.json()['footer_name'],'')
        self.assertEqual(result.headers['cache-control'],'no-store')
        self.assertEqual(self.guest.put(ADMIN,json=self.settings()).status_code,401)
        self.assertEqual(self.admin.put(ADMIN,json=self.settings(),headers={'X-CSRF-Token':''}).status_code,403)
        self.assertEqual(self.admin.put(ADMIN,json=self.settings(),headers={'Origin':'https://other.example'}).status_code,403)
        user=self.admin.post('/api/users',json={'username':'leitor','password':PW,'role':'viewer'})
        self.assertEqual(user.status_code,201,user.text)
        self.guest.headers['X-CSRF-Token']=self.guest.post('/api/login',json={'username':'leitor','password':PW}).json()['csrf_token']
        self.assertEqual(self.guest.put(ADMIN,json=self.settings()).status_code,403)

    def test_manifest_css_and_html_use_saved_data_and_reject_stale_revision(self):
        record=self.admin.put(ADMIN,json=self.settings(display_name='Marca <&> Teste',short_name='Marca',footer_name='Escritório Exemplo',font='georgia',primary='#0b4438'))
        self.assertEqual(record.status_code,200,record.text)
        self.assertEqual(record.json()['revision'],1)
        self.assertEqual(self.guest.get(PUB).json()['footer_name'],'Escritório Exemplo')
        self.assertEqual(self.admin.put(ADMIN,json=self.settings()).status_code,409)
        self.assertEqual(self.admin.put(ADMIN,json=self.settings(revision=1,primary='#ffffff')).status_code,400)
        self.assertEqual(self.admin.put(ADMIN,json=self.settings(revision=1,font='custom')).status_code,400)
        m=self.guest.get('/manifest.webmanifest')
        self.assertEqual(m.json()['name'],'Marca <&> Teste')
        self.assertEqual(m.json()['id'],'/')
        self.assertIn('application/manifest+json',m.headers['content-type'])
        css=self.guest.get('/identity/theme.css').text
        self.assertIn('#0B4438',css);self.assertIn('Georgia',css)
        fixture=Path(self.tmp.name)/'index.html'
        fixture.write_text('<head><title>Fallback</title><meta name="apple-mobile-web-app-title" content="Escriture"></head>')
        result=branded_html(fixture,self.app.state.core.db).body.decode()
        self.assertIn('<title>Marca &lt;&amp;&gt; Teste</title>',result)
        self.assertIn('href="/identity/theme.css?v=1"></head>',result)
        with TestClient(create_app(self.tmp.name)) as reopened:
            self.assertEqual(reopened.get(PUB).json()['short_name'],'Marca')
        with self.app.state.core.db.read() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM audit WHERE entity='installation_identity'").fetchone()[0],1)

    def test_uploaded_icon_is_normalized_no_svg_and_references_manifest_revision(self):
        def upload(raw,name='fixture.png',revision=0):
            return self.admin.post(f'{ADMIN}/assets/icon?revision={revision}',files={'file':(name,raw)})
        self.assertEqual(upload(b'<svg xmlns="http://www.w3.org/2000/svg"/>','bad.svg').status_code,400)
        raw=BytesIO()
        Image.new('RGBA',(256,256),(20,60,100,255)).save(raw,'PNG')
        result=upload(raw.getvalue());self.assertEqual(result.status_code,200,result.text)
        m=self.guest.get('/manifest.webmanifest').json()
        self.assertTrue(all(i['src'].endswith('?v=1') for i in m['icons']))
        for icon in m['icons']:
            r=self.guest.get(icon['src'])
            self.assertEqual(r.headers['content-type'],'image/png')
            with Image.open(BytesIO(r.content)) as im:
                self.assertEqual(f'{im.width}x{im.height}',icon['sizes'])
        self.assertNotIn('assets',self.guest.get(PUB).json())
        self.assertEqual(self.admin.post(f'{ADMIN}/assets/font?revision=1',files={'file':('test.woff2',b'not a font')}).status_code,400)
        self.assertEqual(self.admin.delete(f'{ADMIN}/assets/icon?revision=1').status_code,200)
        self.assertIsNone(self.guest.get(PUB).json()['icon'])


    def test_valid_woff2_requires_authorization_applies_and_reverts(self):
        from fontTools.fontBuilder import FontBuilder
        from fontTools.pens.ttGlyphPen import TTGlyphPen
        font=FontBuilder(1000,isTTF=True)
        font.setupGlyphOrder([".notdef","A"])
        font.setupCharacterMap({65:"A"})
        pen=TTGlyphPen(None)
        pen.moveTo((100,0));pen.lineTo((300,650));pen.lineTo((500,0));pen.closePath()
        font.setupGlyf({".notdef":TTGlyphPen(None).glyph(),"A":pen.glyph()})
        font.setupHorizontalMetrics({".notdef":(600,0),"A":(600,100)})
        font.setupHorizontalHeader(ascent=800,descent=-200)
        font.setupNameTable({"familyName":"Fixture Sans","styleName":"Regular","uniqueFontIdentifier":"FixtureSans","fullName":"Fixture Sans","psName":"FixtureSans"})
        font.setupOS2(sTypoAscender=800,sTypoDescender=-200,usWinAscent=800,usWinDescent=200)
        font.setupPost()
        f=BytesIO()
        font.font.flavor="woff2"
        font.save(f)
        asset=f'{ADMIN}/assets/font?revision=0'
        self.assertEqual(self.admin.post(asset,files={'file':('fixture.woff2',f.getvalue())}).status_code,400)
        uploaded=self.admin.post(asset+'&license_confirmed=true',files={'file':('fixture.woff2',f.getvalue())})
        self.assertEqual(uploaded.status_code,200,uploaded.text)
        result=self.admin.put(ADMIN,json=self.settings(revision=1,font='custom'))
        self.assertEqual(result.status_code,200,result.text)
        self.assertIn('@font-face',self.guest.get('/identity/theme.css').text)
        loaded=self.guest.get('/identity/brand.woff2')
        self.assertEqual(loaded.headers['content-type'],'font/woff2')
        self.assertTrue(loaded.content.startswith(b'wOF2'))
        self.assertEqual(self.admin.delete(f'{ADMIN}/assets/font?revision=2').status_code,200)
        self.assertEqual(self.guest.get(PUB).json()['font'],'system')
