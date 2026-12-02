from backend.app.expansion import expand_query
from pipeline.prepare import clean_html


def test_query_expansion_is_bounded_traceable_and_optional():
    assert expand_query("presents for Abigail", False)["expanded_terms"] == []
    expanded = expand_query("presents for Abigail")
    assert "gifts" in [item["term"] for item in expanded["expanded_terms"]]
    assert all(item["rule"] and item["source"] for item in expanded["expanded_terms"])
    many = expand_query("presents grow catch fish rain vegetables sell birthday community center")
    assert len(many["expanded_terms"]) <= 4
    assert "fish" not in [item["term"] for item in many["expanded_terms"]]
    assert expand_query("Where can I catch a catfish in spring?")["retrieval_text"] == "catch a catfish in spring"


def test_html_cleaner_removes_navigation_and_preserves_table_rows():
    html = '''<div class="mw-parser-output"><div id="toc">Unwanted table of contents</div>
    <p>Catfish can be caught in the <a>river</a>.</p><table><tr><th>Weather</th><td>Rain</td></tr>
    <tr><th>Season</th><td>Spring and Fall</td></tr></table><div class="navbox">Unwanted navigation</div>
    <table><tr><th>Price</th><td>data-sort-value="200"&gt; 200g</td><td>data-sort-value='250' 250g</td></tr></table>
    <table id="navbox"><tr><td>Unwanted site-wide NPC names</td></tr></table><script>alert(1)</script></div>'''
    text = clean_html(html)
    assert "Unwanted" not in text
    assert "alert" not in text
    assert "Weather | Rain" in text
    assert "Season | Spring and Fall" in text
    assert "Price | 200g | 250g" in text
    assert "data-sort-value" not in text
    assert "Catfish can be caught in the" in text
