"""Text inside the XML of Office files."""
import html
from xml.parsers import expat


def decode(raw: str) -> str:
    """The text as shown: every XML entity decoded (&quot; and &#8217; too, not only &amp; &lt; &gt;)."""
    return html.unescape(raw)


def well_formed(xml: str) -> bool:
    try:
        expat.ParserCreate().Parse(xml, True)
        return True
    except expat.ExpatError:
        return False


def safe_edit(before: str, after: str) -> bool:
    """The edit did not break the XML (Word refuses to open a file with broken XML)."""
    return well_formed(after) or not well_formed(before)
