from unittest import TestCase
from unittest.mock import patch
import re
from travel_agent import pdf_export as p

def leg(day,index,note=''):
    return {'type':'transport','name':f'转场事项{day}-{index}','start':f'{8+index:02d}:00','end':f'{8+index:02d}:30','note':note,'gateway_action':'drive_to_airport' if index==0 else None}

def day(n,count=2,note=''):
    return {'day':n,'date':f'2027-09-{n:02d}','items':[leg(n,i,note) for i in range(count)]}

def book(days,photos=None):
    # Inspect only actually rendered text (not the FPDFRecorder probes).
    # Existing fpdf2 production dependency suffices; don't add a runtime PDF parser.
    pdf=p._ItineraryPDF('排版测试');seen=set();rendered={};original=p._text
    def record(target,value,*args,**kwargs):
        if target is pdf:rendered.setdefault(pdf.page_no(),[]).append(str(value))
        return original(target,value,*args,**kwargs)
    with patch.object(p,'_text',side_effect=record):
        p._chapters(pdf,days,photos or {},seen)
    count=pdf.page_no()
    data=bytes(pdf.output())
    assert data.startswith(b'%PDF') and len(re.findall(rb'/Type /Page\b',data))==count
    return ['\n'.join(rendered.get(n,[])) for n in range(1,count+1)]

class SparseChapters(TestCase):
    def test_consecutive_sparse_logistics_share_one_complete_page(self):
        third=day(3);third['items'][0].update(type='attraction',name='实际景点')
        pages=book([day(1),day(2),third]);self.assertEqual(len(pages),2)
        text=pages[0];self.assertIn('2027-09-01',text);self.assertIn('2027-09-02',text)
        for d in (1,2):
            for i in range(2):self.assertIn(f'转场事项{d}-{i}',text)
        self.assertIn('实际景点',pages[1])

    def test_long_content_will_not_force_pair_or_drop_items(self):
        d1=day(1,7,'接驳与开放说明。'*28);d2=day(2,7,'请核对已保存的实际参考班次。'*25);d3=day(3)
        d3['items'][0].update(type='attraction',name='实际景点')
        texts=book([d1,d2,d3]);self.assertGreaterEqual(len(texts),3)
        self.assertFalse(any('2027-09-01' in x and '2027-09-02' in x for x in texts))
        all_text=''.join(texts)
        for d in (1,2):
            for i in range(7):self.assertIn(f'转场事项{d}-{i}',all_text)

    def test_attraction_new_photo_or_already_short_book_never_compacted(self):
        d=day(1);self.assertTrue(p._quiet_transfer(d,1,{}))
        self.assertFalse(p._quiet_transfer(d,1,{(0,0):('已有新图',b'x')}))
        d['items'][0]['type']='attraction';self.assertFalse(p._quiet_transfer(d,1,{}))
        d['items'][0]['type']='shopping';self.assertFalse(p._quiet_transfer(d,1,{}))
        self.assertEqual(len(book([day(1),day(2)])),2)

    def test_short_sparse_hero_expands_without_duplicate_or_page_break(self):
        from io import BytesIO
        from PIL import Image
        def picture(w,h):
            data=BytesIO();Image.new('RGB',(w,h),(143,170,162)).save(data,format='JPEG');return data.getvalue()
        d=day(1,5);d['items'][0].update(type='attraction',name='真实景点')
        for x in d['items'][1:]:x.update(type='rest',gateway_action=None)
        photo=picture(1200,900);pdf=p._ItineraryPDF('短途自适应试验');pdf.add_page();pdf.ln(30);seen=set();heights=[];row_photos=[];intro=p._day_intro;record=p._record
        def check_intro(target,*args,**kw):
            if target is pdf:heights.append(args[-1]);self.assertEqual(args[1][1],photo)
            return intro(target,*args,**kw)
        def check_row(target,*args,**kw):
            if target is pdf:row_photos.append(kw.get('photo'))
            return record(target,*args,**kw)
        with patch.object(p,'_day_intro',side_effect=check_intro),patch.object(p,'_record',side_effect=check_row):
            p._adaptive_short_chapter(pdf,d,1,{(0,0):('真实景点',photo)},seen,new_page=False,compact_opening=True,credit_reserve=12)
        self.assertEqual(pdf.page_no(),1);self.assertEqual(len(heights),1);self.assertGreaterEqual(heights[0],62);self.assertEqual(len(row_photos),5);self.assertTrue(all(x is None for x in row_photos));self.assertFalse(pdf.will_page_break(12))

    def test_low_resolution_and_dense_chapter_fall_back(self):
        from io import BytesIO
        from PIL import Image
        raw=BytesIO();Image.new('RGB',(400,300),(160,180,170)).save(raw,format='JPEG');d=day(1,5);d['items'][0].update(type='attraction',name='小图')
        pdf=p._ItineraryPDF('小图不放大');pdf.add_page();intro=p._day_intro;actual=[]
        def check(target,*args,**kw):
            if target is pdf:actual.append(args[-1])
            return intro(target,*args,**kw)
        with patch.object(p,'_day_intro',side_effect=check):p._adaptive_short_chapter(pdf,d,1,{(0,0):('小图',raw.getvalue())},set(),new_page=False,compact_opening=True)
        self.assertFalse(actual)
        d=day(1,8,'接驳细节。'*20);d['items'][0].update(type='attraction',name='密集日')
        pdf=p._ItineraryPDF('密集回退');pdf.add_page();actual=[]
        with patch.object(p,'_day_intro',side_effect=check):p._adaptive_short_chapter(pdf,d,1,{(0,0):('密集日',raw.getvalue())},set(),new_page=False,compact_opening=True)
        self.assertFalse(actual)

    def test_guide_continues_only_if_complete_content_really_fits(self):
        r={'itinerary':{'days':[]},'constraints':{}};v={'issues':[],'tips':['保存离线手册。']}
        prep={'tasks':[],'total':0,'done':0,'private_hidden':True}
        pdf=p._ItineraryPDF('指南预检');pdf.add_page();pdf.ln(120);y=pdf.get_y()
        with patch('travel_agent.preparation.build',return_value=prep):
            self.assertTrue(p._guide_fits(pdf,r,v,show_sources=False));self.assertEqual(pdf.get_y(),y);self.assertEqual(pdf.page_no(),1)
            p._guide(pdf,r,v,continuous=True,fitted=True,show_sources=False);self.assertEqual(pdf.page_no(),1)
            dense={'issues':[],'tips':['长说明。'*400]};y=pdf.get_y();self.assertFalse(p._guide_fits(pdf,r,dense,show_sources=False));self.assertEqual(pdf.get_y(),y);self.assertEqual(pdf.page_no(),1)
