from ai_gel.tools.documents import create_docx,read_docx,create_pdf,read_pdf
def test_document_roundtrip(tmp_path):
 p=create_docx(tmp_path/'a.docx','Title',[{'heading':'H','text':'Text'}]);assert 'Text' in read_docx(p)
 p=create_pdf(tmp_path/'a.pdf','Title','engineering text');assert 'engineering text' in read_pdf(p)
