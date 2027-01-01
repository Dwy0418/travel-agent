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
