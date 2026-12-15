import re

PATH = "/settings/access/import"


def preview(admin, roster, role="Member"):
    response = admin.post(PATH, role=role, action="preview", roster=roster)
    assert response.status_code == 200
    assert "/activate#invite" not in response.text
    return re.search('name="approval" value="([^"]+)"', response.text)[1]


def tickets(response):
    return re.findall(r"/activate#(invite\.[_A-Za-z0-9-]+)", response.text)


def test_roster_import_is_admin_only_and_requires_exact_preview(chapter):
    admin = chapter.login("admin")
    for who in ("secretary", "president", "member", "alumni"):
        user = chapter.login(who)
        user.get(PATH, 403)
        assert user.post(PATH, action="preview").status_code == 403
    roster = 'Name,Email\nNew Student,new@example.test\nExisting,ADMIN@example.test\n"Doe, Casey",casey@example.test'
    token = preview(admin, roster)
    assert not chapter.one("select id from accounts where email='new@example.test'")
    values = {
        "approval": token,
        "role": "Member",
        "roster": roster,
        "action": "confirm",
    }
    for change, code in [
        ({"role": "Alumni"}, 422),
        ({"role": "President"}, 400),
        ({"roster": "Sid,sid@example.test"}, 422),
        ({"approval": ""}, 422),
    ]:
        assert admin.post(PATH, **(values | change)).status_code == code
    assert chapter.one("select count(*) n from access_links")["n"] == 0
    response = admin.post(PATH, **values)
    assert response.status_code == 200 and len(tickets(response)) == 2
    assert "no-store" in response.headers["Cache-Control"]
    assert chapter.one("select count(*) n from access_links")["n"] == 2
    assert (
        chapter.one(
            "select count(*) n from access_history where action='Invited as Member'"
        )["n"]
        == 2
    )
    assert (
        chapter.one("select role from accounts where email='admin@example.test'")[
            "role"
        ]
        == "President"
    )
    assert (
        chapter.one("select role from accounts where email='casey@example.test'")[
            "role"
        ]
        == "Member"
    )
    assert admin.post(PATH, **values).status_code == 400
    assert "New Student" not in admin.get("/directory").text
    ticket = tickets(response)[0]
    login = chapter.guest()
    assert (
        login.post(
            "/activate",
            ticket=ticket,
            email="new@example.test",
            password=chapter.password,
            confirm=chapter.password,
        ).status_code
        == 302
    )
    assert "New Student" in admin.get("/directory").text
    assert ticket not in admin.get("/settings/access").text


def test_roster_tsv_and_duplicate_safety(chapter):
    admin = chapter.login("admin")
    for roster in [
        "Name,Email",
        "Missing Email",
        "Invalid,email",
        "One,one@example.test\nTwo,ONE@EXAMPLE.TEST",
        "A,a@example.test,Admin",
        "\n".join(f"Test {n},test{n}@example.test" for n in range(101)),
    ]:
        assert admin.post(PATH, roster=roster, action="preview").status_code == 422
    roster = "Full Name\tEmail address\r\nAlum\talum@example.test\r\n"
    token = preview(admin, roster, "Alumni")
    response = admin.post(
        PATH, action="confirm", approval=token, roster=roster, role="Alumni"
    )
    assert len(tickets(response)) == 1
    assert (
        chapter.one("select role from accounts where email='alum@example.test'")["role"]
        == "Alumni"
    )


def test_pending_corrections_revoke_original_link(chapter):
    admin = chapter.login("admin")
    access = "/settings/access"
    initial = admin.post(
        access, action="invite", role="Member", name="Kim", email="kim@example.test"
    )
    uid = chapter.one("select id from accounts where email='kim@example.test'")["id"]
    params = {
        "action": "correct",
        "person": uid,
        "name": "Kai",
        "email": "kai@example.test",
    }
    assert (
        admin.post(access, **(params | {"email": "member@example.test"})).status_code
        == 422
    )
    assert (
        admin.post(access, **(params | {"person": chapter.ids["member"]})).status_code
        == 400
    )
    new = admin.post(access, **params)
    assert len(tickets(new)) == 1 and tickets(initial) != tickets(new)
    account = chapter.guest()
    args = {
        "email": "kai@example.test",
        "password": chapter.password,
        "confirm": chapter.password,
    }
    assert (
        account.post("/activate", **args, ticket=tickets(initial)[0]).status_code == 422
    )
    assert account.post("/activate", **args, ticket=tickets(new)[0]).status_code == 302
    assert "Kai" in account.get("/directory").text
    assert admin.post(access, **params).status_code == 400
