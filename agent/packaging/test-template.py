"""Confere a derivação contra o arquivo original e os componentes efetivamente embarcados."""
from pathlib import Path
from zipfile import ZipFile
from hashlib import sha256
import json

root=Path(__file__).resolve().parents[1]
archive=root/'template/template-app-tauri-desktop-1.2.0_default.zip'
assert sha256(archive.read_bytes()).hexdigest()=='a11bbcd352f8925618e355b77753039a1501b525d616d9b5f8953c588564ff52'
with ZipFile(archive) as z:
    prefix=next(x.split('/')[0]+'/' for x in z.namelist() if x.endswith('/src/layouts/AppLayout.vue'))
    untouched=['src/styles.css','src/services/dialog.ts','src/components/AppModal.vue','src/components/base/BaseDataGrid.vue','src/components/dashboard/DashboardMetricCard.vue','src/components/dashboard/DashboardChartCard.vue']
    for name in untouched:
        assert (root/name).read_bytes()==z.read(prefix+name), name
    shell=(root/'src/layouts/AppLayout.vue').read_text()
    for symbol in ['persistWorkspaceTabs','scrollWorkspaceTabs','saveCustomVisualThemes','globalSearchResults']:
        assert symbol in shell and symbol in z.read(prefix+'src/layouts/AppLayout.vue').decode()
version=(root/'VERSION').read_text().strip()
assert all(json.loads((root/name).read_text())['version']==version for name in ('package.json','app.manifest.json','src-tauri/tauri.conf.json'))
print('Template original, componentes da aplicação e identidade conferidos.')
