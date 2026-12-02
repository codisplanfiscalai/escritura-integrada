"""Compara duas extrações locais dos registros de entradas/saídas de NF-e e NFC-e."""
import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from contextlib import nullcontext
from datetime import date
from pathlib import Path

FIELDS = ('chave', 'direcao', 'data', 'cfop', 'valor_centavos')
TAXES = ('base_icms_centavos', 'icms_centavos', 'outras_centavos')


def integer(value, *, optional=False):
    if optional and value == '':
        return None
    if not re.fullmatch(r'-?[0-9]+', value or ''):
        raise ValueError('valor precisa estar em centavos inteiros')
    return int(value)


def read_rows(path, taxes):
    result = defaultdict(list)
    with path.open(encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle)
        fields = FIELDS + (TAXES if taxes else ())
        if not set(fields).issubset(reader.fieldnames or ()):
            raise ValueError(f'{path.name}: cabeçalho deve conter {", ".join(fields)}')
        for line, row in enumerate(reader, 2):
            try:
                key, direction, day, cfop, value = (row[name] for name in FIELDS)
                if not re.fullmatch(r'[0-9]{44}',key or '') or direction not in ('entrada','saida'):
                    raise ValueError('chave de 44 dígitos ou direção inválida')
                if not re.fullmatch(r'[0-9]{4}',cfop or '') or date.fromisoformat(day).isoformat() != day:
                    raise ValueError('CFOP ou data ISO inválida')
                tax = tuple(integer(row[name], optional=True) for name in TAXES) if taxes else ()
                result[key].append((direction,day,cfop,integer(value),tax))
            except (ValueError,TypeError) as exc:
                raise ValueError(f'{path.name}, linha {line}: {exc}') from exc
    return result


def compare(reference, current, taxes=False, detail=None):
    def summary(rows):
        return {'documentos':len(rows), 'linhas':sum(map(len,rows.values())),
                'valor_centavos':sum(x[3] for doc in rows.values() for x in doc)}
    def cfops(doc):
        values=defaultdict(int)
        for _,_,code,value,_ in doc:
            values[code]+=value
        return dict(values)
    def tax_by_cfop(doc):
        sums=defaultdict(lambda:[0]*len(TAXES))
        for _,_,code,_,values in doc:
            for i,value in enumerate(values):
                sums[code][i]+=value
        return dict(sums)
    metrics=('ausente','excedente','data_ou_direcao','total_documental','valor_por_cfop',
             'desdobramento','tributos_divergentes','tributos_incompletos')
    counts=dict.fromkeys(metrics,0)
    for key in sorted(set(reference)|set(current)):
        ref,cur=reference.get(key,[]),current.get(key,[])
        issues=[]
        if not ref or not cur:
            issues.append('ausente' if ref else 'excedente')
        else:
            if {r[:2] for r in ref}!={r[:2] for r in cur}:issues.append('data_ou_direcao')
            if sum(r[3] for r in ref)!=sum(r[3] for r in cur):issues.append('total_documental')
            if cfops(ref)!=cfops(cur):issues.append('valor_por_cfop')
            same_lines=Counter(r[:4] for r in ref)==Counter(r[:4] for r in cur)
            if not same_lines:issues.append('desdobramento')
            if taxes:
                if any(None in r[4] for r in ref+cur):issues.append('tributos_incompletos')
                elif tax_by_cfop(ref)!=tax_by_cfop(cur) or (same_lines and Counter(ref)!=Counter(cur)):
                    issues.append('tributos_divergentes')
        for issue in issues:counts[issue]+=1
        if issues and detail is not None:
            detail.write(json.dumps({'chave':key,'motivos':issues,'linhas_referencia':ref,'linhas_escritura':cur},ensure_ascii=False)+'\n')
    differing=any(counts[k] for k in metrics[:-1])
    status='divergente' if differing else 'inconclusivo' if counts['tributos_incompletos'] or not reference else 'equivalente_no_recorte'
    return {'resultado':status,'referencia':summary(reference),'escritura':summary(current),
            'chaves_por_ocorrencia':counts,'tributos_solicitados':taxes}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('referencia',type=Path);parser.add_argument('escritura',type=Path)
    parser.add_argument('--tributos',action='store_true',help='conferir também base, crédito ICMS e Outras')
    parser.add_argument('--detalhes',type=Path,help='criar JSONL privado com as chaves divergentes; nunca sobrescreve')
    args=parser.parse_args()
    try:
        reference,current=(read_rows(path,args.tributos) for path in (args.referencia,args.escritura))
        with args.detalhes.open('x',encoding='utf-8') if args.detalhes else nullcontext() as detail:
            report=compare(reference,current,args.tributos,detail)
    except (ValueError,OSError) as exc:parser.error(str(exc))
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if report['resultado']=='equivalente_no_recorte' else 1


if __name__=='__main__':
    raise SystemExit(main())
