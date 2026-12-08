"""Generate a truthful, editable NCKH report from actual StreamGuard evidence.

Never fill in metrics from synthetic examples when real datasets are missing.
Report is a draft until a human checks the data provenance and Kafka/browser run.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from datetime import datetime,timezone
from docx import Document
from docx.shared import Cm,Pt,RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT,WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from storage import ROOT
from acceptance import DATA_PATHS,sha256
from dataset_manager import source_path,source_digest


def load_json(path):
    try:return json.loads(Path(path).read_text(encoding='utf8'))
    except (OSError,ValueError):return None


def style(doc):
    sec=doc.sections[0];sec.top_margin=Cm(2.2);sec.bottom_margin=Cm(2.0)
    sec.left_margin=Cm(2.8);sec.right_margin=Cm(2.2)
    styles=doc.styles
    normal=styles['Normal'];normal.font.name='DejaVu Sans';normal.font.size=Pt(10)
    normal.font.color.rgb=RGBColor(32,44,61)
    normal.paragraph_format.space_after=Pt(6)
    normal.paragraph_format.line_spacing=1.15
    for name,size in [('Title',22),('Heading 1',15),('Heading 2',12),('Heading 3',11)]:
        st=styles[name];st.font.name='DejaVu Sans';st.font.size=Pt(size);st.font.bold=True
        st.font.color.rgb=RGBColor(25,54,108)
        st.paragraph_format.space_before=Pt(12)
        st.paragraph_format.space_after=Pt(5)
    sec.header.paragraphs[0].text='STREAMGUARD  •  ĐỀ TÀI NGHIÊN CỨU KHOA HỌC'
    sec.header.paragraphs[0].runs[0].font.size=Pt(8)
    sec.header.paragraphs[0].runs[0].font.color.rgb=RGBColor(99,111,129)
    footer=sec.footer.paragraphs[0];footer.alignment=WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run('Bản thảo học thuật • Chỉ sử dụng số liệu đã được kiểm chứng • ')
    field=OxmlElement('w:fldSimple');field.set(qn('w:instr'),'PAGE');footer._p.append(field)


def para(doc,text='',bold_start=None):
    p=doc.add_paragraph()
    if bold_start and text.startswith(bold_start):
        p.add_run(bold_start).bold=True;p.add_run(text[len(bold_start):])
    else:p.add_run(text)
    return p


def bullet(doc,text):
    p=doc.add_paragraph(style='List Bullet');p.add_run(text);return p


def table(doc,head,rows):
    t=doc.add_table(rows=1,cols=len(head));t.style='Light Shading Accent 1';t.alignment=WD_TABLE_ALIGNMENT.CENTER
    for j,h in enumerate(head):
        c=t.rows[0].cells[j];c.text=str(h);c.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
        for run in c.paragraphs[0].runs:run.font.bold=True
    for row in rows:
        cells=t.add_row().cells
        for j,cell in enumerate(row):
            cells[j].text=str(cell)
            cells[j].vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
    doc.add_paragraph()
    return t


def display(val,scale=None):
    if val is None:return 'Không xác định / N/A'
    if isinstance(val,bool):return 'Có' if val else 'Không'
    if isinstance(val,float):return f'{val:.4f}' if scale is None else f'{val*scale:.2f}'
    return str(val)


def build(out,report_root=None):
    root=Path(report_root) if report_root else ROOT/'reports'
    research=load_json(root/'research/RUN_STATUS.json') or {'datasets':{}}
    audit=load_json(root/'acceptance/ACCEPTANCE_STATUS.json') or {}
    doc=Document();style(doc)
    title=doc.add_paragraph(style='Title');title.alignment=WD_ALIGN_PARAGRAPH.CENTER
    title.add_run('NGHIÊN CỨU VÀ XÂY DỰNG HỆ THỐNG PHÁT HIỆN GIAO DỊCH BẤT THƯỜNG TRÊN LUỒNG DỮ LIỆU CÓ KHẢ NĂNG THÍCH NGHI')
    sub=doc.add_paragraph();sub.alignment=WD_ALIGN_PARAGRAPH.CENTER
    sub.add_run('StreamGuard — Website thương mại điện tử tích hợp Machine Learning').bold=True
    p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER
    p.add_run('BẢN THẢO BÁO CÁO NGHIÊN CỨU KHOA HỌC').bold=True
    para(doc,'Đơn vị: ...........................................................')
    para(doc,'Sinh viên thực hiện: ............................................')
    para(doc,'Giảng viên hướng dẫn: ...........................................')
    para(doc,'Ngày tạo tự động: '+datetime.now(timezone.utc).strftime('%d/%m/%Y (UTC)'))
    para(doc,'CHÚ Ý: Đây là bản thảo dựa trên mã nguồn và bằng chứng hiện có. Chỉ nộp báo cáo kết quả chính thức sau khi xác minh ba bộ dữ liệu gốc, chạy kiểm thử HTTP và Kafka thực tế, kiểm tra lại mọi kết luận.')
    doc.add_page_break()
    doc.add_heading('TÓM TẮT',level=1)
    para(doc,'StreamGuard là một nguyên mẫu nghiên cứu tích hợp website thương mại điện tử và phát hiện giao dịch bất thường. Hệ thống tổ chức ba vai trò Khách hàng, Người bán và Quản trị viên; sử dụng Isolation Forest để phát hiện bất thường, đối chứng với Local Outlier Factor và One-Class SVM trên dữ liệu phù hợp. Một quy tắc tần suất giao dịch (mặc định 5 giao dịch của cùng một khách hàng trong 60 giây) hỗ trợ phát hiện hành vi giao dịch dồn dập. Cảnh báo do người bán kiểm tra; hệ thống không tự động tuyên bố gian lận hay hủy đơn hàng.')
    tests=audit.get('tests',{})
    para(doc,'Trạng thái kiểm chứng: '+tests.get('status','chưa chạy')+'. Báo cáo tổng hợp dataset: '+ ('đã xử lý đủ các file tại máy' if research.get('research_complete') else 'chưa đủ bằng chứng từ ba dataset').lower()+'. Kafka và browser vẫn cần kiểm chứng trên môi trường Windows có Docker/Flask. Không suy diễn số liệu chưa đo được.')
    doc.add_heading('1. GIỚI THIỆU ĐỀ TÀI',level=1)
    doc.add_heading('1.1. Bài toán và mục tiêu',level=2)
    para(doc,'Trong website thương mại điện tử, giao dịch có thể bất thường do giá trị lớn, khác biệt so với lịch sử chi tiêu, thay đổi đặc trưng phân phối hoặc được thực hiện dồn dập. Nghiên cứu nhằm thiết kế quy trình tiếp nhận, lưu, trích xuất đặc trưng, phát hiện và cảnh báo giao dịch trong khi vẫn duy trì hoạt động đơn hàng.')
    doc.add_heading('1.2. Phạm vi',level=2)
    for item in ['Ba vai trò Customer, Seller, Admin với quyền truy cập dữ liệu phân tách.',
                 'Đặt hàng và ghi nhận giao dịch; thanh toán và vận chuyển ở chế độ mô phỏng.',
                 'Phát hiện bất thường không đồng nghĩa chứng minh gian lận.',
                 'Nghiên cứu xử lý luồng bằng Kafka + Python consumer; không bắt buộc Spark/Flink.',
                 'Tích hợp giao diện song ngữ Việt–Anh; dữ liệu sản phẩm do người bán nhập được giữ nguyên.']:
        bullet(doc,item)
    doc.add_heading('2. KIẾN TRÚC VÀ THIẾT KẾ HỆ THỐNG',level=1)
    para(doc,'Kiến trúc thực thi: Trình duyệt → Flask (xác thực và đặt hàng) → SQLite (Order, Transaction, Outbox) → Kafka Publisher → Kafka Broker → Kafka Consumer → Isolation Forest / quy tắc tần suất → Cập nhật kết quả → Cảnh báo Seller. Khi không chạy Kafka, luồng phân tích có thể xử lý inline cho mục đích demo; hai chế độ phải được phân biệt trong báo cáo.')
    table(doc,['Tầng','Công nghệ / trách nhiệm'],[
        ('Frontend','HTML, CSS, Jinja; trang riêng theo vai trò, responsive, Việt–Anh'),
        ('Backend','Flask; phân quyền, kiểm tra đầu vào, CSRF, mật khẩu băm'),
        ('Database','SQLite với khóa ngoại, giao dịch nguyên tử, bảng order/alert/history/outbox'),
        ('Machine Learning','scikit-learn: Isolation Forest chính; LOF và One-Class SVM đối chứng'),
        ('Streaming','Apache Kafka với Publisher/Consumer; kiểm tra transaction_id và idempotency'),
        ('Adaptive Learning','PSI trên đặc trưng amount; tái huấn luyện bằng dữ liệu quá khứ đã được chấm normal')])
    doc.add_heading('2.1. Quy trình cảnh báo',level=2)
    para(doc,'Một giao dịch được tạo khi người mua thanh toán mô phỏng; mã đơn và mã giao dịch được lưu trong SQLite. Hệ thống kiểm tra tần suất và điểm Isolation Forest. Nếu có bất thường, chỉ sinh cảnh báo; người bán tương ứng xem và đánh dấu xử lý. Admin có quyền theo dõi nhưng không được xử lý cảnh báo thay người bán.')
    doc.add_heading('2.2. Quy tắc 5 giao dịch / 60 giây',level=2)
    para(doc,'Với mỗi giao dịch mới tại thời điểm t, tính số giao dịch đã lưu thuộc cùng khách hàng trong đoạn [t − 60 giây, t], cộng chính giao dịch mới. Khi số lượng ≥ 5, gắn cờ velocity bất kể số tiền của từng giao dịch. Một thông điệp Kafka lặp không tạo giao dịch hoặc cảnh báo thứ hai nhờ khóa giao dịch duy nhất.')
    doc.add_heading('3. PHƯƠNG PHÁP VÀ THIẾT KẾ THỰC NGHIỆM',level=1)
    doc.add_heading('3.1. Dữ liệu đầu vào',level=2)
    table(doc,['Nguồn','Ý nghĩa / nhãn','Đặc điểm cần lưu ý'],[
        ('Online Retail','Giao dịch hóa đơn; không có nhãn gian lận chuẩn','Gom InvoiceNo + CustomerID; loại hóa đơn hủy, Quantity/UnitPrice không hợp lệ; GBP'),
        ('Credit Card Fraud Detection','Class 0/1 có nhãn đánh giá','Time, Amount, V1–V28; không có customer_id nên không kiểm tra 5/60 theo người dùng'),
        ('Cosmetics Shop','Clickstream và purchase, không có nhãn fraud','Lọc purchase; ước lượng nhóm sự kiện theo user/session/giây, không coi là đơn thật')])
    doc.add_heading('3.2. Đặc trưng và mô hình',level=2)
    para(doc,'Mô hình website thương mại điện tử sử dụng Quantity, UnitPrice trung bình, TotalAmount, TransactionHour, TransactionFrequency và CustomerAvgAmount. Khối nghiên cứu so sánh Isolation Forest, LOF (novelty=True) và One-Class SVM trên cùng lát cắt thời gian và tiền xử lý. Các giá trị từ dataset Credit Card (đặc trưng V1–V28) không bị ép thành đặc trưng thương mại điện tử.')
    doc.add_heading('3.3. Chia dữ liệu theo thời gian và hạn chế sai lệch',level=2)
    para(doc,'Các thí nghiệm chia tập theo thời gian với 70% dữ liệu ban đầu để huấn luyện và 30% giai đoạn sau để đánh giá. StandardScaler chỉ được fit trên phần train. Đối với Credit Card, tập train chỉ lấy giao dịch được gán Class=0, do đó đây là baseline semi-supervised; phải mô tả rõ nếu trình bày so sánh. Fixed, Periodic và Drift-triggered được chấm điểm trên cửa sổ tương lai trước, rồi mới được phép cập nhật từ các giao dịch đã quan sát và mô hình dự đoán normal; không dùng nhãn tương lai để huấn luyện.')
    doc.add_heading('3.4. Chỉ số đo lường',level=2)
    para(doc,'Trên tập có nhãn hợp lệ: Precision = TP/(TP+FP), Recall = TP/(TP+FN), F1 = 2·Precision·Recall/(Precision+Recall), FPR = FP/(FP+TN). Trên dữ liệu không có nhãn chuẩn: chỉ báo cáo tỷ lệ cảnh báo, PSI/KS, thời gian fit/predict. Đối với luồng Kafka, đo throughput, độ trễ từ phát sinh đến kết quả và CPU/RAM trên hệ thống đang chạy; không dùng thời gian dự đoán offline để thay thế độ trễ Kafka.')
    doc.add_heading('4. KẾT QUẢ THỰC NGHIỆM VÀ KIỂM CHỨNG',level=1)
    para(doc,'Mục này được tạo tự động từ các tệp bằng chứng đang tồn tại. Các ô không có dữ liệu được ghi “Chưa có kết quả”, không tự điền số liệu giả.')
    rows=[]
    for name in ('retail','credit','cosmetics'):
        item=research.get('datasets',{}).get(name,{})
        rows.append((name,item.get('status','MISSING'),str(item.get('raw_rows','—')),
                     str(item.get('records','—')),'Có' if item.get('truncated') else ('Không' if 'truncated' in item else '—')))
    table(doc,['Dataset','Trạng thái','Số dòng đọc','Dòng phân tích','Cắt dữ liệu'],rows)
    for kind in ('retail','credit','cosmetics'):
        record=research.get('datasets',{}).get(kind,{})
        evidence=load_json(root/'research'/kind/'evidence.json')
        local_source=source_path(kind,DATA_PATHS[kind])
        verified_for_report=(evidence is not None and record.get('status') in ('PROCESSED','PARTIAL','SCOPE_LIMITED')
            and record.get('input_sha256')==evidence.get('source_sha256')
            and local_source.exists() and source_digest(local_source)==record.get('input_sha256'))
        if not verified_for_report:
            continue
        doc.add_heading('Kết quả '+kind,level=2)
        quality=evidence['raw_quality'];res=evidence['research']
        para(doc,'SHA-256: '+str(evidence.get('source_sha256','chưa có'))+'. Gốc dữ liệu chưa được xác minh tự động; số dòng dùng: '+str(res['total_rows'])+'.')
        values=[]
        for item in res['models']:
            values.append((item['model'],display(item['precision']),display(item['recall']),display(item['f1']),
                           display(item['flagged_rate']),display(item['fit_ms'])+' ms'))
        table(doc,['Thuật toán','Precision','Recall','F1','Tỷ lệ cảnh báo','Thời gian fit'],values)
        para(doc,'Định dạng: 3 mô hình được huấn luyện/đánh giá trên cùng tập dữ liệu. Nếu nguồn không có nhãn gian lận, các chỉ số Precision/Recall/F1 bằng N/A và không được đưa vào kết luận độ chính xác.')
    doc.add_heading('4.1. Bộ kiểm thử chức năng',level=2)
    output=tests.get('output','')
    para(doc,'Pytest: '+tests.get('status','NOT_RUN')+'. '+ (output.strip().splitlines()[-1] if output.strip() else 'Chưa có log kiểm thử.'))
    para(doc,'Đã kiểm tra offline các vấn đề về phân quyền dữ liệu, băm mật khẩu, nhận diện giao dịch thứ 5, chống cảnh báo trùng, đặc trưng đầu vào và bảo vệ bằng chứng. Bộ test HTTP bị bỏ qua tại môi trường tạo báo cáo nếu Flask chưa được cài, nên không coi các trang web là đã nghiệm thu hoàn chỉnh.')
    doc.add_heading('4.2. Minh họa thuật toán với dữ liệu mô phỏng (KHÔNG phải kết quả Kaggle)',level=2)
    synthetic=load_json(root/'demo_synthetic/comparison.json')
    if synthetic:
        table(doc,['Thuật toán','Tỷ lệ cảnh báo','F1','Thời gian fit (ms)'],[
            (r['algorithm'],display(r['anomaly_rate']), 'N/A – không có nhãn',display(r['fit_ms']))
            for r in synthetic.get('results',[])])
        para(doc,'Các con số trên là kết quả thực chạy của tập SYNTHETIC_vnd_baseline.csv đi kèm dự án, chỉ dùng minh họa khả năng chạy thuật toán; không được coi là bằng chứng đánh giá gian lận ngoài thực tế.')
    else:para(doc,'Chưa có thực nghiệm mô phỏng tại thời điểm tạo báo cáo.')
    doc.add_heading('5. THẢO LUẬN VÀ GIỚI HẠN',level=1)
    bullet(doc,'Không thể kết luận mô hình nào vượt trội trước khi có số liệu kiểm chứng trên cả ba dataset thật, nhiều cửa sổ thời gian và các lần chạy tái lập.')
    bullet(doc,'Online Retail/Cosmetics không có nhãn fraud; không sử dụng tỷ lệ cảnh báo như Precision hoặc F1.')
    bullet(doc,'Tần suất sự kiện mua hàng của Cosmetics khác về bản chất với 5 đơn hàng đã được tạo trong SQLite.')
    bullet(doc,'PSI/KS cung cấp tín hiệu thay đổi phân phối, không tự chứng minh việc tái huấn luyện giúp mô hình tốt hơn; cần so sánh các chính sách và chi phí cập nhật.')
    bullet(doc,'Do chưa có bằng chứng Docker/Kafka trực tiếp trong môi trường này, không khẳng định đạt throughput, latency hay tải CPU/RAM của hệ thống thực.')
    bullet(doc,'Chưa triển khai thanh toán/vận chuyển thương mại thật theo đúng phạm vi tài liệu Word; cần đánh giá bảo mật và khả năng mở rộng trước khi triển khai thực tế.')
    doc.add_heading('6. KẾT LUẬN VÀ CÔNG VIỆC CẦN HOÀN THÀNH',level=1)
    para(doc,'Sản phẩm đã hình thành nền tảng thương mại điện tử ba vai trò, các luồng ghi nhận giao dịch, phát hiện bất thường bằng Isolation Forest, đối chứng hai thuật toán, cảnh báo cho người bán và công cụ nghiên cứu dữ liệu. Mã nguồn đủ để báo cáo tiến độ, trình diễn nguyên lý, kiến trúc và kế hoạch thực nghiệm. Một kết luận NCKH chính thức cần kết quả trên dữ liệu công khai thực, xác nhận tích hợp Kafka và xem xét sai số thống kê theo thời gian.')
    for item in ['Cài Flask và chạy đủ bộ kiểm thử HTTP trên Windows/PyCharm.',
                 'Tải Online Retail, Credit Card Fraud và Cosmetics Shop; xác minh nguồn và SHA-256.',
                 'Chạy `python research.py --full --out reports/research` rồi chạy lại `python acceptance.py`.',
                 'Chạy Kafka thực qua Docker, tạo đơn mới và lưu bằng chứng `verify_stream.py`, log và thống kê CPU/RAM.',
                 'Bổ sung bảng số liệu đã đo, ảnh chụp giao diện, kết luận khoa học và thông tin tác giả.']:
        bullet(doc,item)
    doc.add_heading('TÀI LIỆU THAM KHẢO VÀ CƠ SỞ YÊU CẦU',level=1)
    for item in [
        '1. ĐẶC TẢ YÊU CẦU PHẦN MỀM.docx – Hệ thống thương mại điện tử tích hợp phát hiện giao dịch bất thường bằng Machine Learning (tài liệu do nhóm cung cấp).',
        '2. PROMPT XÂY DỰNG WEBSITE THƯƠNG MẠI ĐIỆN TỬ.docx – phạm vi 3 vai trò, đa ngôn ngữ và streaming (tài liệu do nhóm cung cấp).',
        '3. Kaggle Online Retail: https://www.kaggle.com/datasets/carrie1/ecommerce-data',
        '4. Kaggle Credit Card Fraud Detection: https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud',
        '5. Kaggle Cosmetics Shop: https://www.kaggle.com/datasets/mkechinov/ecommerce-events-history-in-cosmetics-shop',
    ]:para(doc,item)
    destination=Path(out);destination.parent.mkdir(parents=True,exist_ok=True)
    doc.save(destination)
    return {'path':str(destination),
            'dataset_statuses':{k:research.get('datasets',{}).get(k,{}).get('status','MISSING')
                                for k in ('retail','credit','cosmetics')},
            'draft_only':True}


def main():
    p=argparse.ArgumentParser(description='Build editable StreamGuard NCKH draft from evidence')
    p.add_argument('--out',default='reports/BAO_CAO_NCKH_DU_THAO.docx')
    a=p.parse_args();print(json.dumps(build(a.out),ensure_ascii=False,indent=2))

if __name__=='__main__':
    main()
