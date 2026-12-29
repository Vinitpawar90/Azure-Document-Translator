"""English Azure leaves in a translation is translated in a second pass (leftover_english).

Azure is never called: the stand-in "translates" a piece by tagging it [मराठी:...].
"""
import io
import zipfile

from app.services.text import leftover_english as le

# from a real Marathi translation of a research paper: Azure kept these in English
MARATHI = [
    '2021 मध्ये, लेखकांनी "Chatbot Implementation in Customer Service Industry through Deep Neural Networks" '
    'सादर केले, जे International Conference on Computational Performance Evaluation मध्ये प्रकाशित झाले. '
    'या पेपरमध्ये Sequence-to-Sequence (Seq2Seq) मॉडेल वापरले गेले, ज्यामध्ये RNNs आणि LSTM स्तरांवर आधारित होती.',
    'Hussain et al. (2021) यांनी "Engineering Chatbots" या शीर्षकाचा अभ्यास सादर केला.',
]


def _stand_in(sent):
    def translate(pieces):
        sent.extend(pieces)
        return [f"[मराठी:{len(p)}]" for p in pieces]
    return translate


def test_quoted_titles_and_names_are_translated():
    sent = []
    out = le.finish_texts(list(MARATHI), _stand_in(sent))
    assert "Chatbot Implementation in Customer Service Industry through Deep Neural Networks" in sent
    assert "International Conference on Computational Performance Evaluation" in sent
    assert "Engineering Chatbots" in sent
    assert "Customer Service" not in out[0] and "Engineering Chatbots" not in out[1]
    assert out[0].startswith('2021 मध्ये, लेखकांनी "[मराठी:')  # quotes kept around the translated title


def test_short_forms_are_sent_again_codes_stay():
    # every word is tried (Azure decides; the glossary keeps what must stay), codes are not words
    sent = []
    out = le.finish_texts(list(MARATHI), _stand_in(sent))
    assert "LSTM" in sent and "RNNs" in sent
    assert "Seq2Seq" not in sent and "Seq2Seq" in out[0]


def test_words_in_capitals_are_tried_again_in_small_letters():
    # Azure leaves "HI" alone (it takes it for a short form) but translates "hi"
    def azure(pieces):
        return ["नमस्कार" if p == "hi" else "ग्राहक सेवा" if p == "customer service" else p for p in pieces]

    out = le.finish_texts(["HI", "CUSTOMER SERVICE", "OK"], azure, "mr")
    assert out == ["नमस्कार", "ग्राहक सेवा", "OK"]  # what still will not translate is kept, not lost


def test_pass_runs_even_when_azure_left_everything_in_english():
    # a slide of a few words Azure did not translate at all: nothing in the target script yet
    sent = []
    out = le.finish_texts(["HI TEAM", "Welcome"], _stand_in(sent), "hi")
    assert sorted(sent) == ["HI TEAM", "Welcome"] and "TEAM" not in out[0]


def test_numbers_codes_letters_and_roman_numerals_stay():
    sent = []
    text = "पॉलिसी क्रमांक AB12345, योजना A, भाग II आणि IV, GPT-4 वापरले."
    assert le.finish_texts([text], _stand_in(sent), "mr") == [text] and sent == []


def test_hindi_left_in_an_english_translation_is_translated():
    sent = []
    out = le.finish_texts(["The policy covers the family. कृपया ध्यान दें: premium is yearly."],
                          _stand_in(sent), "en")
    assert sent == ["कृपया ध्यान दें"]
    assert "कृपया" not in out[0].replace("[मराठी", "")


def test_addresses_glossary_names_and_bracketed_english_stay(monkeypatch):
    monkeypatch.setattr(le.glossary, "terms", lambda: ["Bajaj Life"])
    text = ("संपर्क someone@example.com किंवा www.example.com वर करा. Bajaj Life ची योजना. "
            "डीप लर्निंग (deep learning) वापरले जाते.")
    sent = []
    out = le.finish_texts([text], _stand_in(sent))
    assert sent == [] and out == [text]


def test_english_is_not_sent_again_into_a_latin_script_target():
    # into English or French, English words are the translation, not text left behind
    sent = []
    text = 'In 2021, the authors presented "Chatbot Implementation in Customer Service".'
    assert le.finish_texts([text], _stand_in(sent), "fr") == [text] and sent == []
    assert le.finish_texts([text], _stand_in(sent)) == [text] and sent == []  # target unknown


def test_piece_that_stays_english_is_left_alone():
    # a name Azure will not translate even on its own: the first translation is kept
    out = le.finish_texts(list(MARATHI), lambda pieces: list(pieces))
    assert out == MARATHI


def test_a_failure_keeps_the_first_translation():
    def broken(pieces):
        raise RuntimeError("Azure down")
    assert le.finish_texts(list(MARATHI), broken) == MARATHI


def _docx(runs):
    body = "".join(f"<w:r><w:t xml:space=\"preserve\">{r}</w:t></w:r>" for r in runs)
    xml = f'<w:document><w:body><w:p>{body}</w:p></w:body></w:document>'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", xml)
    return out.getvalue()


def test_word_file_title_split_over_runs_is_translated_in_place():
    # the title starts in one (bold) run and ends in the next: its translation goes into the first
    content = _docx(["लेखकांनी &quot;Chatbot Implementation in ", "Customer Service&quot; सादर केले, ",
                     "जे खूप उपयुक्त आहे."])
    sent = []
    out = le.finish_office_file(content, ".docx", _stand_in(sent))
    xml = zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml").decode()
    assert sent == ["Chatbot Implementation in Customer Service"]
    assert "Customer" not in xml and xml.count("<w:t") == 3  # runs (and their formatting) kept
    assert "[मराठी:42]" in xml.split("</w:t>")[0]


def test_other_office_files_are_returned_unchanged():
    assert le.finish_office_file(b"not a zip", ".xlsx", _stand_in([])) == b"not a zip"
    assert le.finish_office_file(b"not a zip", ".docx", _stand_in([])) == b"not a zip"
