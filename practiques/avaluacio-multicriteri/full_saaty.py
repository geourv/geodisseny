"""Build the reusable Saaty workbooks (3–9 criteria) using LibreOffice headless.

The default definition contains synthetic examples only. A private definition
can supply teacher_cases. Give each run a new output directory under sandbox/.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

NS={'office':'urn:oasis:names:tc:opendocument:xmlns:office:1.0',
    'table':'urn:oasis:names:tc:opendocument:xmlns:table:1.0',
    'style':'urn:oasis:names:tc:opendocument:xmlns:style:1.0',
    'text':'urn:oasis:names:tc:opendocument:xmlns:text:1.0',
    'fo':'urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0',
    'number':'urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0'}
for key,value in NS.items():ET.register_namespace(key,value)

def sha(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def record(path,data):
    with path.open('x',encoding='utf-8') as stream:json.dump(data,stream,ensure_ascii=False,indent=2,allow_nan=False);stream.write('\n')


def elem(parent,tag,attrs=None,text=None):
    def q(name):
        prefix,local=name.split(':',1);return '{'+NS[prefix]+'}'+local
    value=ET.SubElement(parent,q(tag),{q(k):str(v) for k,v in (attrs or {}).items()})
    value.text=text;return value


def column(n):
    result=''
    while n:n,r=divmod(n-1,26);result=chr(65+r)+result
    return result


def ref(row,col):return '[.$'+column(col)+'$'+str(row)+']'


def span(row,first,last):return '[.$'+column(first)+'$'+str(row)+':.$'+column(last)+'$'+str(row)+']'


def parse_judgement(address):
    # Text fractions deliberately avoid spreadsheet date interpretation.
    return (f'IF({address}="";0;IFERROR(IF(ISNUMBER({address});{address};'
        f'IF(ISERROR(FIND("/";{address}));VALUE({address});'
        f'VALUE(LEFT({address};FIND("/";{address})-1))/VALUE(MID({address};FIND("/";{address})+1;20))));-1))')


def spreadsheet(path,config,variants=None):
    document=ET.Element('{'+NS['office']+'}document',{
        '{'+NS['office']+'}version':'1.3','{'+NS['office']+'}mimetype':'application/vnd.oasis.opendocument.spreadsheet',
        'xmlns:of':'urn:oasis:names:tc:opendocument:xmlns:of:1.2'})
    styles=elem(document,'office:automatic-styles')
    for name,fmt,decimals in [('decimal','number',8),('short','number',3),('percent','percentage',3),('textual','text',0)]:
        style=elem(styles,'number:'+fmt+'-style',{'style:name':name})
        if fmt=='text':elem(style,'number:text-content')
        else:
            elem(style,'number:number',{'number:decimal-places':decimals,'number:min-integer-digits':1})
            if fmt=='percentage':elem(style,'number:text',text='%')
    for name,background,editable in [('body','#FFFFFF',False),('ratio','#FFFFFF',False),('input','#E6F2FF',True),
            ('answer','#EDF6EB',False),('heading','#DDE8F5',False),('title','#DDE8F5',False)]:
        style=elem(styles,'style:style',{'style:name':name,'style:family':'table-cell',
            'style:data-style-name':'textual' if name=='input' else 'short' if name=='ratio' else 'decimal'})
        elem(style,'style:table-cell-properties',{'fo:background-color':background,
            'fo:wrap-option':'wrap','style:vertical-align':'middle',
            'style:cell-protect':'none' if editable else 'protected',
            'fo:border':'0.3pt solid #C7CDD4'})
        elem(style,'style:text-properties',{'fo:font-family':'Liberation Sans','fo:font-size':'11pt',
            'fo:font-weight':'bold' if name in ('heading','title') else 'normal'})
    for name,width in [('small','1.1cm'),('code','3cm'),('label','5cm'),('matrix','2.1cm'),('result','3.5cm')]:
        style=elem(styles,'style:style',{'style:name':name,'style:family':'table-column'})
        elem(style,'style:table-column-properties',{'style:column-width':width})
    hidden=elem(styles,'style:style',{'style:name':'hidden','style:family':'table-row'})
    elem(hidden,'style:table-row-properties',{'style:row-height':'0.5cm'})
    for name,height in [('normalrow','0.7cm'),('longrow','1.5cm'),('judgementrow','1.2cm')]:
        style=elem(styles,'style:style',{'style:name':name,'style:family':'table-row'})
        elem(style,'style:table-row-properties',{'style:min-row-height':height,'style:use-optimal-row-height':'true'})
    body=elem(document,'office:body');book=elem(body,'office:spreadsheet')
    validations=elem(book,'table:content-validations')
    validation=elem(validations,'table:content-validation',{'table:name':'saaty',
        'table:condition':'of:cell-content-is-in-list('+ ';'.join('"'+s+'"' for s in config['saaty_scale'])+')',
        'table:allow-empty-cell':'true','table:display-list':'unsorted'})
    message=elem(validation,'table:error-message',{'table:display':'true','table:message-type':'stop','table:title':'Escala de Saaty'})
    elem(message,'text:p',text='Tria un judici de la llista; les fraccions són text, no dates.')

    def make_sheet(name,n=None,example=False,variant=None):
        data={};merges={}
        def put(r,c,value='',formula=None,style='body',validate=False):data[r,c]=(value,formula,style,validate)
        def line(r,text,style='body'):put(r,2,text,style=style);merges[r,2]=max(10,(n or 0)+2)
        if n is None:
            instructions=[
                'AHP DE SAATY · PROJECTE PER PARELLES',
                'El full calcula pesos; la parella decideix i justifica els judicis.',
                '1. Trieu AHP-3, AHP-4, etc., segons el nombre de factors. Els altres fulls són plantilles independents.',
                '2. Empleneu autoria, tema, noms de criteris i noms de capes a les cel·les blaves. No hi poseu restriccions.',
                '3. Compareu importància del factor de la FILA respecte del de la COLUMNA. Empleneu només el triangle superior.',
                '4. Trieu el judici al desplegable: 1 igual; 3 moderada; 5 forta; 7 molt forta; 9 extrema; 2/4/6/8 intermedis.',
                '5. 1/3, 1/5, etc. expressen que el factor de la columna és més important. Utilitzeu la llista per evitar dates.',
                '6. La diagonal 1 i les comparacions inverses es calculen. Documenteu les raons de cada acord a sota.',
                '7. Els pesos apareixen quan hi ha noms únics i tots els judicis vàlids. No cal modificar fórmules.',
                '8. Es calcula el vector propi principal normalitzat amb 200 iteracions de potència i control del residu.',
                '9. CI = (lambda_max - n)/(n-1); CR = CI/RI. RI de Saaty (1980), taula indicada a cada full.',
                '10. CR < 0,10 és una convenció de consistència, no una validació de les dades, els criteris o la decisió.',
                '11. Si CR és alt, reviseu els judicis i les seves raons. No canvieu valors només per fer baixar el número.',
                '12. Copieu pesos amb precisió suficient i conserveu ordre factor–capa. La fórmula GDAL assumeix factors 0–1 alineats.',
                '13. Les restriccions i la cobertura queden fora de la matriu. La puntuació només és vàlida dins del domini admès i conegut.',
                '14. Exemple és un càlcul construït: 2 × 3 = 6; pesos 0,6 / 0,3 / 0,1. No són pesos per al vostre projecte.',
                '15. Per a un escenari nou, duplica el full triat i identifica els nous judicis. Un acord de parella no és participació territorial.',
                '16. Full sense macros. Les fórmules estan protegides per evitar errors; es pot desprotegir sense contrasenya i consultar les files auxiliars.',
                'Referències: Saaty (1980), The Analytic Hierarchy Process; Saaty (2008), Decision making with the analytic hierarchy process.',
                'La guia LLEGIU-ME explica àmbit, fonts, graella, funcions, sensibilitat, pòster i informe.']
            for r,text in enumerate(instructions,1):line(r,text,'title' if r==1 else 'body')
        else:
            line(1,'EXEMPLE CONSTRUÏT · NO SÓN ELS PESOS DEL PROJECTE' if example else f'AHP · {n} factors · acord de la parella','title')
            line(2,'Blau = entrada; verd = resultat. Importància de la fila respecte de la columna. La diagonal i les inverses són automàtiques.')
            put(3,2,'Tema');put(3,3,'Exemple construït' if example else '',style='input');merges[3,3]=n+3
            put(4,2,'Persona 1');put(4,3,style='input');merges[4,3]=n+3
            put(5,2,'Persona 2');put(5,3,style='input');merges[5,3]=n+3
            put(7,2,'ID',style='heading');put(7,3,'Nom del factor',style='heading')
            for j in range(n):put(7,4+j,f'C{j+1}',style='heading')
            upper=iter(config['example']['upper_triangle'] if example else [])
            judgements=(variant or {}).get('upper')
            k=0
            for i in range(n):
                put(8+i,2,f'C{i+1}')
                label=(config['example']['labels'][i] if example else variant['label_names'][i]
                    if variant and 'label_names' in variant else f'Factor {i+1}' if variant and variant.get('labels',True) else '')
                put(8+i,3,label,style='input')
                for j in range(n):
                    if i==j:put(8+i,4+j,1,style='ratio')
                    elif i<j:
                        value=next(upper) if example else (judgements[k] if judgements is not None else '')
                        put(8+i,4+j,value,style='input',validate=True);k+=1
                    else:put(8+i,4+j,formula=f'IF({ref(100+j,4+i)}>0;1/{ref(100+j,4+i)};"")',style='ratio')
            if variant and variant.get('duplicate'):put(9,3,'Factor 1',style='input')
            line(18,'1 = igual; 3/5/7/9 = preferència creixent per la fila; 1/3, etc. = preferència per la columna. No són puntuacions de llocs.')
            for j,text in enumerate(['ID','Factor','Pes (suma 1)','Banda GDAL','Capa de factor preparada'],2):put(21,j,text,style='heading')
            for i in range(n):
                put(22+i,2,f'C{i+1}');put(22+i,3,formula=ref(8+i,3))
                put(22+i,4,formula=f'IF(AND({ref(99,13)};{ref(96,13)}<{config["residual_tolerance"]});{ref(110+config["iterations"],4+i)};"")',style='answer')
                put(22+i,5,column(1+i));put(22+i,6,f'f{i+1}' if example else '',style='input');merges[22+i,6]=n+3
            for r,label in [(34,'lambda_max'),(35,'CI'),(36,'RI'),(37,'CR'),(38,'Suma pesos'),(39,'Residu propi')]:put(r,2,label)
            ready=f'AND({ref(99,13)};{ref(96,13)}<{config["residual_tolerance"]})'
            put(34,4,formula=f'IF({ready};AVERAGE({span(320,4,n+3)});"")',style='answer')
            put(35,4,formula=f'IF(ISNUMBER({ref(34,4)});MAX(0;({ref(34,4)}-{n})/{n-1});"")',style='answer')
            put(36,4,config['random_index'][str(n)],style='answer')
            put(37,4,formula=f'IF(ISNUMBER({ref(35,4)});{ref(35,4)}/{ref(36,4)};"")',style='answer')
            put(38,4,formula=f'IF({ready};SUM([.$D$22:.$D${21+n}]);"")',style='answer')
            put(39,4,formula=f'IF({ref(99,13)};{ref(96,13)};"")',style='answer')
            line(41,'');put(41,2,formula=f'IF(NOT({ref(99,13)});"PENDENT: completa noms únics i tots els judicis vàlids";IF(NOT({ready});"REVISAR CÀLCUL: no convergeix";IF({ref(37,4)}<{config["cr_reference"]};"CR < 0,10: consistència dins de la convenció; justifiqueu igualment els criteris";"CR >= 0,10: reviseu els judicis i les seves raons")))',style='answer')
            terms=[]
            for i in range(n):terms.extend([f'SUBSTITUTE(FIXED({ref(22+i,4)};12;TRUE());",";".")',f'"*{column(1+i)}'+(' + ' if i<n-1 else '')+'"'])
            put(43,2,formula=f'IF({ready};CONCATENATE("where({column(n+1)} == 1, ";'+ ';'.join(terms)+';", -9999)");"La fórmula GDAL apareixerà amb els pesos. Conserva l’ordre de bandes indicat.")');merges[43,2]=n+3
            line(44,f'Assigna A–{column(n)} als factors 0–1 i {column(n+1)} a estat admès i conegut = 1. Declara NoData de sortida −9999.')
            line(46,'JUSTIFICACIÓ DELS ACORDS · Hipòtesi/preferència de la parella, no consulta feta a actors reals','heading')
            k=0
            for i in range(n):
                for j in range(i+1,n):
                    r=47+k;k+=1;put(r,2,f'C{i+1} / C{j+1}');put(r,3,formula=ref(8+i,4+j))
                    put(r,4,'',style='input');merges[r,4]=n+3
            # Numeric matrix and an explicit power iteration; no macros/add-ins.
            for i in range(n):
                for j in range(n):
                    formula=('1' if i==j else parse_judgement(ref(8+i,4+j)) if i<j
                        else f'IF({ref(100+j,4+i)}>0;1/{ref(100+j,4+i)};0)')
                    put(100+i,4+j,formula=formula)
            for j in range(n):
                put(109,4+j,formula=f'SUM([.${column(4+j)}$100:.${column(4+j)}${99+n}])')
                put(110,4+j,1/n)
            for r in range(111,111+config['iterations']):
                denominator=f'SUMPRODUCT({span(109,4,n+3)};{span(r-1,4,n+3)})'
                for i in range(n):put(r,4+i,formula=f'IFERROR(SUMPRODUCT({span(100+i,4,n+3)};{span(r-1,4,n+3)})/{denominator};0)')
            last=110+config['iterations']
            for i in range(n):put(320,4+i,formula=f'IFERROR(SUMPRODUCT({span(100+i,4,n+3)};{span(last,4,n+3)})/{ref(last,4+i)};0)')
            residuals=[f'ABS(SUMPRODUCT({span(100+i,4,n+3)};{span(last,4,n+3)})-AVERAGE({span(320,4,n+3)})*{ref(last,4+i)})' for i in range(n)]
            put(96,13,formula='MAX('+ ';'.join(residuals)+')')
            conditions=[]
            from fractions import Fraction
            scale=[float(Fraction(s)) for s in config['saaty_scale']]
            for i in range(n):
                conditions.extend([f'LEN(TRIM({ref(8+i,3)}))>0',f'COUNTIF([.$C$8:.$C${7+n}];{ref(8+i,3)})=1'])
                for j in range(i+1,n):conditions.append('OR('+ ';'.join(f'ABS({ref(100+i,4+j)}-{v:.16g})<1E-10' for v in scale)+')')
            put(99,13,formula='AND('+ ';'.join(conditions)+')')
        sheet=elem(book,'table:table',{'table:name':name,'table:protected':'true'})
        for c in range(1,14):elem(sheet,'table:table-column',{'table:style-name':('small' if c==1 else 'code' if c==2 else 'label' if c==3 else 'result' if c==4 else 'matrix')})
        covered=set()
        for (r,c),last_col in merges.items():covered.update((r,k) for k in range(c+1,last_col+1))
        for r in range(1,max(k[0] for k in data)+1):
            rowattrs={'table:visibility':'collapse'} if r>=90 else {'table:style-name':
                'longrow' if n is None or r in (1,2,18,41,43,44,46) else 'judgementrow' if r>=47 else 'normalrow'}
            row=elem(sheet,'table:table-row',rowattrs)
            for c in range(1,14):
                if (r,c) in covered:elem(row,'table:covered-table-cell');continue
                value,formula,style,validate=data.get((r,c),('',None,'body',False))
                attrs={'table:style-name':style}
                if (r,c) in merges:attrs['table:number-columns-spanned']=merges[r,c]-c+1
                if validate:attrs['table:content-validation-name']='saaty'
                if formula:attrs['table:formula']='of:='+formula
                elif isinstance(value,(int,float)):attrs.update({'office:value-type':'float','office:value':value})
                elif value!='':attrs['office:value-type']='string'
                item=elem(row,'table:table-cell',attrs)
                if not formula and value!='':elem(item,'text:p',text=str(value))
    make_sheet('INICI')
    make_sheet('Exemple',3,True)
    for n in config['criterion_counts']:make_sheet('AHP-'+str(n),n)
    for name,variant in (variants or {}).items():make_sheet(name,variant['n'],variant=variant)
    with path.open('xb') as stream:stream.write(ET.tostring(document,encoding='utf-8',xml_declaration=True))


def build_spreadsheet(output, definition):
    output.mkdir(parents=True, exist_ok=False)
    snapshot=output/'sources';snapshot.mkdir()
    shutil.copyfile(__file__,snapshot/'preparar.py');shutil.copyfile(definition, snapshot / 'ahp.json')
    config=json.loads((snapshot/'ahp.json').read_text())
    spreadsheet(output/'saaty-parella.fods',config)
    variants={
        'Coherent':{'n':3,'upper':['2','6','3']},
        'Inconsistent':{'n':3,'upper':['9','1/9','9']},
        'Incomplet':{'n':3,'upper':['2','','3']},
        'Invalid':{'n':3,'upper':['0','6','3']},
        'Duplicat':{'n':3,'upper':['2','6','3'],'duplicate':True}}
    for n in config['criterion_counts']:
        variants['Igual-'+str(n)]={'n':n,'upper':['1']*(n*(n-1)//2)}
        variants['Variat-'+str(n)]={'n':n,'upper':[config['saaty_scale'][(i*n+j)%len(config['saaty_scale'])]
            for i in range(n) for j in range(i+1,n)]}
    spreadsheet(output/'comprovacio.fods',config,variants)
    spreadsheet(output/'saaty-docent.fods',config,config['teacher_cases'])
    version=subprocess.check_output(['libreoffice','--version'],text=True).strip()
    for fmt in ('xlsx','ods'):
        destination=output/fmt;destination.mkdir()
        command=['libreoffice','-env:UserInstallation='+(output/('profile-'+fmt)).as_uri(),
            '--headless','--convert-to',fmt,'--outdir',str(destination),
            *[str(output/name) for name in ('saaty-parella.fods','comprovacio.fods','saaty-docent.fods')]]
        result=subprocess.run(command,capture_output=True,text=True,timeout=150)
        record(output/('conversion-'+fmt+'.json'),{'command':command,'returncode':result.returncode,'stdout':result.stdout,'stderr':result.stderr,'version':version})
        assert result.returncode==0 and (destination/('saaty-parella.'+fmt)).is_file(),result.stdout+result.stderr
    record(output/'manifest.json',{'ok':True,'version':version,'source_sha256':sha(snapshot/'preparar.py'),
        'definition_sha256':sha(snapshot/'ahp.json'),'files':{str(p.relative_to(output)):sha(p) for p in output.glob('*/*') if p.is_file() and p.suffix in ('.xlsx','.ods')},'human_approved':False})
    print(json.dumps({'ok':True,'directory':str(output),'version':version}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for FODS, ODS and XLSX")
    parser.add_argument("--definition", type=Path,
                        default=Path(__file__).parent / "plantilles" / "ahp-public.json")
    args = parser.parse_args()
    build_spreadsheet(args.output.resolve(), args.definition.resolve(strict=True))
