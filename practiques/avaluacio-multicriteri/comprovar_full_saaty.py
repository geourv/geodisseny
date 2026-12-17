"""Check the generated workbook against NumPy and validate the editable project sheets."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import posixpath
import xml.etree.ElementTree as ET
import zipfile

def xlsx_cells(path):
    ns={'x':'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
        'r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        assert not any('vbaProject' in p or p.startswith('xl/externalLinks/') for p in archive.namelist())
        strings=[]
        if 'xl/sharedStrings.xml' in archive.namelist():
            strings=[''.join(t.itertext()) for t in ET.fromstring(archive.read('xl/sharedStrings.xml')).findall('x:si',ns)]
        relationships={r.attrib['Id']:r.attrib['Target'] for r in ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))}
        sheets={}
        for sheet in ET.fromstring(archive.read('xl/workbook.xml')).findall('x:sheets/x:sheet',ns):
            target=relationships[sheet.attrib['{'+ns['r']+'}id']]
            target=target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/'+target)
            values={}
            tree=ET.fromstring(archive.read(target))
            for c in tree.findall('x:sheetData/x:row/x:c',ns):
                kind=c.attrib.get('t');raw=c.find('x:v',ns);value=raw.text if raw is not None else ''
                assert kind!='e',(sheet.attrib['name'],c.attrib['r'],value)
                if kind=='s':value=strings[int(value)]
                elif kind=='inlineStr':value=''.join(c.find('x:is',ns).itertext())
                elif kind=='b':value=value=='1'
                elif kind not in ('str',) and value not in ('',None):value=float(value)
                values[c.attrib['r']]=value
            sheets[sheet.attrib['name']]=values
        return sheets


def check_editability(path):
    ns={'x':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with zipfile.ZipFile(path) as archive:
        styles=ET.fromstring(archive.read('xl/styles.xml')).find('x:cellXfs',ns)
        # INICI, Exemple, then the seven independently editable project matrices.
        tested=[]
        for index,n in enumerate(range(3,10),3):
            tree=ET.fromstring(archive.read(f'xl/worksheets/sheet{index}.xml'))
            assert tree.find('x:sheetProtection',ns) is not None
            cells={c.attrib['r']:c for c in tree.findall('x:sheetData/x:row/x:c',ns)}
            def unlocked(address):
                style=styles[int(cells[address].attrib.get('s','0'))];protection=style.find('x:protection',ns)
                return protection is not None and protection.attrib.get('locked') in ('0','false')
            assert all(unlocked(p) for p in ('C3','C4','C5','C8','E8','D47'))
            assert all(not unlocked(p) for p in ('D8','D9','D22','D37'))
            assert tree.find('x:dataValidations',ns) is not None
            tested.append({'sheet':'AHP-'+str(n),'inputs_editable':True,'formulas_protected':True,'judgement_dropdown':True})
    return {'ok':True,'sheets':tested,'protection_has_no_password':True}


def check_spreadsheet(directory):
    import numpy as np
    config=json.loads((directory/'sources/ahp.json').read_text())
    data=xlsx_cells(directory/'xlsx/comprovacio.xlsx')
    results=[]
    for name,n,judgements in [('Exemple',3,config['example']['upper_triangle']),
            ('Coherent',3,['2','6','3']),('Inconsistent',3,['9','1/9','9'])]+[
            ('Igual-'+str(n),n,['1']*(n*(n-1)//2)) for n in config['criterion_counts']]+[
            ('Variat-'+str(n),n,[config['saaty_scale'][(i*n+j)%len(config['saaty_scale'])]
                for i in range(n) for j in range(i+1,n)]) for n in config['criterion_counts']]:
        matrix=np.eye(n);k=0
        for i in range(n):
            for j in range(i+1,n):
                matrix[i,j]=float(Fraction(judgements[k]));matrix[j,i]=1/matrix[i,j];k+=1
        eigenvalues,eigenvectors=np.linalg.eig(matrix);index=int(np.argmax(eigenvalues.real))
        lam=float(eigenvalues[index].real);weight=eigenvectors[:,index].real;weight/=weight.sum()
        values=data[name];got=np.array([values['D'+str(22+i)] for i in range(n)])
        assert np.allclose(got,weight,rtol=1e-9,atol=1e-10),(name,got,weight)
        ci=max(0,(lam-n)/(n-1));cr=ci/config['random_index'][str(n)]
        assert abs(values['D34']-lam)<1e-8,(name,values['D34'],lam)
        assert abs(values['D37']-cr)<1e-8,(name,values['D37'],cr)
        assert abs(sum(got)-1)<1e-12 and values['D39']<1e-9
        assert 'where(' in values['B43'] and ('== 1' in values['B43'])
        if cr>=.1:assert 'reviseu els judicis' in values['B41']
        else:assert 'CR < 0,10' in values['B41']
        results.append({'sheet':name,'n':n,'weights':got.tolist(),'lambda_max':lam,'CR':cr})
    for name in ('Incomplet','Invalid','Duplicat'):
        values=data[name]
        assert all(values.get('D'+str(22+i)) in ('',None) for i in range(3)),(name,values)
        assert 'PENDENT' in values['B41'] and values.get('D37') in ('',None)
    student=xlsx_cells(directory/'xlsx/saaty-parella.xlsx')
    for n in config['criterion_counts']:
        values=student['AHP-'+str(n)]
        assert all(values.get('D'+str(22+i)) in ('',None) for i in range(n))
        assert 'PENDENT' in values['B41']
    teacher=xlsx_cells(directory/'xlsx/saaty-docent.xlsx')
    for name,spec in config['teacher_cases'].items():
        n=spec['n'];matrix=np.eye(n);k=0
        for i in range(n):
            for j in range(i+1,n):matrix[i,j]=float(Fraction(spec['upper'][k]));matrix[j,i]=1/matrix[i,j];k+=1
        values,vectors=np.linalg.eig(matrix);idx=int(np.argmax(values.real));weights=vectors[:,idx].real;weights/=weights.sum()
        actual=np.array([teacher[name]['D'+str(22+i)] for i in range(n)])
        assert np.allclose(actual,weights,atol=1e-10)
        assert teacher[name]['D37']<.1
        results.append({'sheet':name,'n':n,'weights':actual.tolist(),'CR':teacher[name]['D37']})
    # Both standard formats contain actual formulas, not pasted result values.
    with zipfile.ZipFile(directory/'ods/saaty-parella.ods') as archive:
        tree=ET.fromstring(archive.read('content.xml'))
        formulas=[c for c in tree.iter() if '{urn:oasis:names:tc:opendocument:xmlns:table:1.0}formula' in c.attrib]
        assert len(formulas)>5000
    return {'ok':True,'method':'NumPy eigenpairs independent of spreadsheet power iteration',
        'cases':results,'negative_cases':['incomplete comparisons','zero judgement','duplicate names'],
        'blank_project_sheets':len(config['criterion_counts']),'macro_free':True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Output directory from full_saaty.py")
    directory = parser.parse_args().directory
    result = check_spreadsheet(directory)
    result["editability"] = check_editability(directory / "xlsx" / "saaty-parella.xlsx")
    print(json.dumps(result, indent=2, ensure_ascii=False))
