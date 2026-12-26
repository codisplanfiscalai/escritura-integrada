"""Rebuild derived ECF reference chart from exact official XLSX."""
import argparse
import json
from pathlib import Path
from app.sped_generator.ecf_charts import extract_charts, PATH

if __name__ == '__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('workbook', type=Path)
    ap.add_argument('--output', type=Path, default=PATH)
    args=ap.parse_args()
    chart=extract_charts(args.workbook.read_bytes())
    # One row per line for legible review without a binary workbook.
    def compact(v): return json.dumps(v,ensure_ascii=False,separators=(',',':'))
    head={k:v for k,v in chart.items() if k!='sheets'}
    pieces=[compact(head)[:-1]+',"sheets":{']
    for i,(name,rows) in enumerate(chart['sheets'].items()):
        if i: pieces[-1]+=','
        pieces += [compact(name)+':['+',\n'.join(compact(row) for row in rows)+']']
    pieces+=['}}']
    args.output.write_text('\n'.join(pieces)+'\n',encoding='utf-8')
