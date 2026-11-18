"""Harvest explicit documentation glossary tables/lists, never infer from code."""
import json
import re
from pathlib import Path
from bs4 import BeautifulSoup
from .common import read,write,contained,digest


def markdown_entries(raw,record):
    lines=raw.decode('utf-8').splitlines();entries=[];section='';headers=None
    if not re.search(r'\b(glossary|glossaire|acronyms|abbreviations)\b',record.get('title','')+' '+ '\n'.join(lines[:5]),re.I):return [],[]
    for number,line in enumerate(lines,1):
        if line.startswith('#'):section=line.lstrip('# ').strip();headers=None
        if not line.lstrip().startswith('|'):continue
        cells=[c.strip().replace('\\|','|') for c in re.split(r'(?<!\\)\|',line.strip().strip('|'))]
        if all(re.fullmatch(r':?-+:?',c) for c in cells):continue
        if cells[0].casefold() in ('term','acronym','abbreviation','message'):
            headers=[c.casefold() for c in cells];continue
        if not headers or len(cells)!=len(headers) or len(cells)<2:continue
        row=dict(zip(headers,cells));links=[]
        for label,uri in re.findall(r'\[([^\]]+)\]\((https?://[^\s)]+)\)',row.get('source','')):links.append(dict(title=label,uri=uri,verification='Linked by supplied document; page not reverified.'))
        entries.append(dict(term=cells[0],meaning=cells[1],notes=row.get('notes',''),section=section,source=record,source_links=links,locator='Markdown glossary row, line '+str(number),line_start=number,line_end=number,excerpt=line,extraction='Explicit supplied Markdown table; definitions are not inferred from code.'))
    notes=[];in_notes=False
    for line in lines:
        if re.match(r'^#+\s+.*(?:notes|gaps|conflicts)',line,re.I):in_notes=True
        elif line.startswith('#'):in_notes=False
        if in_notes and line.startswith('- '):notes.append(dict(text=line[2:],source=record))
    return entries,notes


def harvest(root):
    cap=read(root/'evidence/capture.json');entries=[];examined=[];notes=[]
    supplemental=root/'evidence/supplemental-sources.json'
    records=cap['records']+(read(supplemental)['records'] if supplemental.exists() else [])
    for record in records:
        if record.get('source_type') not in ('confluence','html','local'):continue
        raw=contained(root,record['local_path']).read_bytes()
        if digest(raw)!=record['sha256']:raise ValueError('Captured glossary evidence changed')
        if Path(record.get('source_path',record.get('title',''))).suffix.lower()=='.md':
            found,warnings=markdown_entries(raw,record);entries+=found;notes+=warnings
            if found:examined.append(record)
            continue
        try:
            value=json.loads(raw);body=value.get('body',{}).get('storage',{}).get('value','')
        except (ValueError,AttributeError):body=raw.decode(errors='replace')
        soup=BeautifulSoup(body,'html.parser');title=record.get('title','')
        whole=bool(re.search(r'\b(glossary|glossaire|abbreviations|acronyms)\b',title,re.I))
        sections=[soup] if whole else []
        if not whole:
            for heading in soup.find_all(re.compile('^h[1-6]$')):
                if not re.search(r'\b(glossary|glossaire|abbreviations|acronyms)\b',heading.get_text(),re.I):continue
                for sibling in heading.next_siblings:
                    if getattr(sibling,'name','') in ('h1','h2','h3','h4','h5','h6'):break
                    if getattr(sibling,'find_all',None):sections.append(sibling)
        if not sections:continue
        examined.append(record)
        for section in sections:
            rows=([section] if getattr(section,'name',None)=='tr' else [])+section.find_all('tr')
            for row in rows:
                cells=row.find_all(['td','th'],recursive=False)
                if len(cells)<2 or all(c.name=='th' for c in cells):continue
                term=cells[0].get_text(' ',strip=True);meaning=' '.join(c.get_text(' ',strip=True) for c in cells[1:])
                if term.casefold() in ('term','acronym','abbreviation','terme','acronyme') and meaning.casefold() in ('meaning','definition','description','signification','expanded form'):continue
                if term and meaning:entries.append(dict(term=term,meaning=meaning,source=record,locator='Explicit glossary table row',extracted_row_html=str(row),extraction='Parsed glossary text; HTML/entity normalization is not a verbatim quotation. Original page bytes remain bound by source.sha256.'))
            for dt in section.find_all('dt'):
                dd=dt.find_next_sibling('dd')
                if dd:entries.append(dict(term=dt.get_text(' ',strip=True),meaning=dd.get_text(' ',strip=True),source=record,locator='Explicit glossary definition list'))
    unique={ (e['term'],e['meaning'],e['source']['sha256']):e for e in entries }
    result=dict(entries=list(unique.values()),glossary_documents=examined,notes=notes,method='Explicit documentation glossary only; conflicting definitions retained. Linked pages are not automatically verified.',gaps=[] if entries else [dict(owner='solution-owner',reason='No extractable glossary found in captured accessible documentation. This does not prove no glossary exists.',next_evidence='Provide a trusted glossary page or restore missing source access.')])
    write(root/'outputs/glossary.json',result);return result
