from unittest import TestCase
from io import BytesIO
from pypdf import PdfReader
from travel_agent import pdf_export as p

def leg(day,index,note=''):
    return {'type':'transport','name':f'转场事项{day}-{index}','start':f'{8+index:02d}:00','end':f'{8+index:02d}:30','note':note,'gateway_action':'drive_to_airport' if index==0 else None}

def day(n,count=2,note=''):
    return {'day':n,'date':f'2027-09-{n:02d}','items':[leg(n,i,note) for i in range(count)]}

def book(days,photos=None):
    pdf=p._ItineraryPDF('排版测试');seen=set();p._chapters(pdf,days,photos or {},seen)
    return PdfReader(BytesIO(bytes(pdf.output())))

class SparseChapters(TestCase):
    def test_consecutive_sparse_logistics_share_one_complete_page(self):
        third=day(3);third['items'][0].update(type='attraction',name='实际景点')
        b=book([day(1),day(2),third]);self.assertEqual(len(b.pages),2)
        text=b.pages[0].extract_text().replace("\x00","");self.assertIn('2027-09-01',text);self.assertIn('2027-09-02',text)
        for d in (1,2):
            for i in range(2):self.assertIn(f'转场事项{d}-{i}',text)
        self.assertIn('实际景点',b.pages[1].extract_text())

    def test_long_content_will_not_force_pair_or_drop_items(self):
        d1=day(1,7,'接驳与开放说明。'*28);d2=day(2,7,'请核对已保存的实际参考班次。'*25);d3=day(3)
        d3['items'][0].update(type='attraction',name='实际景点')
        b=book([d1,d2,d3]);texts=[q.extract_text().replace("\x00","") for q in b.pages];self.assertGreaterEqual(len(texts),3)
        self.assertFalse(any('2027-09-01' in x and '2027-09-02' in x for x in texts))
        all_text=''.join(texts)
        for d in (1,2):
            for i in range(7):self.assertIn(f'转场事项{d}-{i}',all_text)

    def test_attraction_new_photo_or_already_short_book_never_compacted(self):
        d=day(1);self.assertTrue(p._quiet_transfer(d,1,{}))
        self.assertFalse(p._quiet_transfer(d,1,{(0,0):('已有新图',b'x')}))
        d['items'][0]['type']='attraction';self.assertFalse(p._quiet_transfer(d,1,{}))
        d['items'][0]['type']='shopping';self.assertFalse(p._quiet_transfer(d,1,{}))
        self.assertEqual(len(book([day(1),day(2)]).pages),2)
