def test_root_redirects_to_demo(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers.get("location") == "/demo"


def test_demo_page_is_served(client):
    response = client.get("/demo")
    assert response.status_code == 200, response.text
    assert "text/html" in response.headers.get("content-type", "")
    assert "AfiBuild Local Console" in response.text
