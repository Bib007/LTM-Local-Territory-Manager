"""Local editable reading copies, derived solely from the frozen export snapshot."""
from resource_paths import templates_dir
from pdf_export import pdf_document, text, fmt
import qrcode
import re


def chunks(rows, size):
    return [rows[i:i+size] for i in range(0,len(rows),size)] or [[]]


def field(name,value,x,y,w,h,size=10):
    return name,value,(x,y,x+w,y+h),size


def front_pdf(state):
    from readable_export import png_image
    language=state['settings'].get('print_profiles',{}).get('front',{}).get('form_language','da')
    english=language=='en'
    path=templates_dir()/('S-12-E-source.png' if english else 'S-12-source.png')
    raw,iw,ih=png_image(path.read_bytes())
    W,H=841.89,595.28
    w=780;h=w*ih/iw;x=(W-w)/2;y=(H-h)/2
    areas={a['id']:a.get('name','') for a in state['areas']}
    urls={p['card_id']:p['url'] for p in state.get('public_maps',[])}
    pages=[];form_pages=[]
    for c in state['cards']+state.get('archived_cards',[]):
        rows=c.get('front_addresses') or c.get('addresses') or []
        blocks=chunks(rows,12)
        original=c.get('addresses') or []
        total=sum(int(r.get('count') or 0) for r in original)
        unknown=not original or any(r.get('count_unknown') for r in original)
        for index,block in enumerate(blocks,1):
            commands=['q %.3f 0 0 %.3f %.3f %.3f cm /Im1 Do Q'%(w,h,x,y)]
            commands.append(text(x,H-19,('Reading copy' if english else 'Læsekopi')+' · '+str(index)+' / '+str(len(blocks)),9))
            top=y+h
            fx=x+w*(.165 if english else .26)
            nx=x+w*(.768 if english else .81)
            fields=[field('territory_name',c.get('name') or areas.get(c.get('area_id'),''),fx,top-h*.205,x+w*(.64 if english else .66)-fx,h*.048,12),
                    field('territory_number',c['number'],nx,top-h*.205,x+w*.927-nx,h*.048,12)]
            qr_url=urls.get(c['id'])
            right=x+w*(.79 if qr_url else .93)
            left=x+w*.07
            start=top-h*(.25 if english else .30)-14
            step=h*.034
            count_w=72
            commands.append(text(right-count_w,start+step+2,'Visits' if english else 'Besøg',9))
            for row_index in range(12):
                r=block[row_index] if row_index<len(block) else {}
                numbers=r.get('display_numbers') or r.get('numbers') or r.get('from','')
                label=' – '.join(filter(None,(' '.join(filter(None,(r.get('road',''),str(numbers or '')))),r.get('extra_road'),r.get('extra_numbers'))))
                visits=('unknown' if english else 'ukendt') if r.get('count_unknown') else r.get('count','')
                yy=start-row_index*step
                fields.extend([field('street_%02d'%(row_index+1),label,left,yy,right-left-count_w-8,step-1,11),
                               field('visits_%02d'%(row_index+1),visits,right-count_w,yy,count_w,step-1,11)])
            if index==len(blocks) and not c.get('temporary'):
                yy=start-12*step
                commands.append(text(left,yy+3,'Total' if english else 'I alt',10))
                fields.append(field('total_visits',('unknown' if english else 'ikke angivet') if unknown else total,right-count_w,yy,count_w,step-1,11))
            if qr_url:
                code=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,box_size=1,border=4)
                code.add_data(qr_url);code.make(fit=True);matrix=code.get_matrix()
                extent=w*.14;unit=extent/len(matrix);qx=x+w*.84;qy=y+h*.19
                commands.append('1 g %.3f %.3f %.3f %.3f re f 0 g'%(qx,qy,extent,extent))
                for i,row in enumerate(matrix):
                    for j,black in enumerate(row):
                        if black:commands.append('%.4f %.4f %.4f %.4f re f'%(qx+j*unit,qy+(len(matrix)-i-1)*unit,unit,unit))
                commands.append(text(qx,qy+extent+4,'QR · digitalt kort',8))
            pages.append(commands);form_pages.append(fields)
    if not pages:
        pages=[[text(40,550,'Ingen distriktskort.',12)]];form_pages=[[]]
    return pdf_document(pages,W,H,image=(raw,iw,ih,'png'),page_fields=form_pages)


def ib_pdf(state):
    W,H=595.28,841.89
    pages=[];form_pages=[]
    english=state['settings'].get('print_profiles',{}).get('back',{}).get('form_language','da')=='en'
    def natural(value):return [(0,int(part)) if part.isdigit() else (1,part.casefold()) for part in re.split(r'(\d+)',value)]
    by_card={}
    for item in state['ib']:
        by_card.setdefault(item['card_id'],[]).append(item)
    for c in state['cards']+state.get('archived_cards',[]):
        rows=sorted(by_card.get(c['id'],[]),key=lambda r:(natural(r['road']),natural(r['number']),r['id']))
        blocks=chunks(rows,28)
        for index,block in enumerate(blocks,1):
            commands=[text(32,802,'DO NOT CALL' if english else 'ØNSKER IKKE BESØG',14),text(32,776,'Terr. no.' if english else 'Kort nr.',11),
                      text(420,776,'%d / %d'%(index,len(blocks)),10),
                      text(35,745,'Street' if english else 'Vejnavn',10),text(330,745,'House no. / unit' if english else 'Husnummer / lejlighed',9),text(475,745,'Date' if english else 'Dato',10)]
            fields=[field('territory_number',c['number'],88,770,270,18,11)]
            for row_index in range(28):
                row=block[row_index] if row_index<len(block) else {}
                yy=720-row_index*24
                commands.append('.75 G 0.3 w 32 %.2f m 563 %.2f l S 0 g'%(yy-3,yy-3))
                fields.extend([field('road_%02d'%(row_index+1),row.get('road',''),35,yy,285,20,10),
                               field('number_%02d'%(row_index+1),row.get('number',''),330,yy,135,20,10),
                               field('date_%02d'%(row_index+1),row.get('date_text') or fmt(row.get('date')),475,yy,86,20,10)])
            pages.append(commands);form_pages.append(fields)
    if not pages:
        pages=[[text(40,800,'Ingen distriktskort.',12)]];form_pages=[[]]
    return pdf_document(pages,W,H,page_fields=form_pages)
