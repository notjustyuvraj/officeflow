"""Flask workflow tests. Run after installing requirements.txt."""
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
_TEST_HOME = tempfile.TemporaryDirectory(prefix="officeflow-meeting-tests-")
os.environ["DATABASE_URL"] = ""
os.environ["OFFICEFLOW_INSTANCE_DIR"] = str(Path(_TEST_HOME.name) / "instance")
os.environ["OFFICEFLOW_UPLOAD_DIR"] = str(Path(_TEST_HOME.name) / "uploads")
os.environ["SECRET_KEY"] = "test-only-secret-do-not-use-in-production"
os.environ["APP_TIMEZONE"] = "Asia/Kolkata"

try:
    import app as officeflow  # noqa: E402
    from officeflow_security import daily_office_pin  # noqa: E402
except ModuleNotFoundError as exc:
    # Route tests need the project's requirements installed. Keep dependency-free
    # regression tests runnable in build environments without network/package access.
    raise unittest.SkipTest(f"Flask integration dependencies are not installed: {exc.name}") from exc


class MeetingWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        officeflow.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        cls.client = officeflow.app.test_client()

    def setUp(self):
        with officeflow.db_session() as db:
            for table in ["startup_meeting_requests", "startup_requirements", "startup_milestones", "meeting_attendance", "meeting_attendees", "meeting_attachments", "tasks", "reports", "attendance", "meetings", "startups", "users"]:
                db.execute(f"DELETE FROM {table}")
            db.execute("INSERT INTO users (id, username, full_name, password_hash, role, active, created_at) VALUES (1,'admin','Admin User','x','admin',1,'2026-01-01')")
            db.execute("INSERT INTO users (id, username, full_name, password_hash, role, active, created_at) VALUES (2,'invited','Invited Intern','x','intern',1,'2026-01-01')")
            db.execute("INSERT INTO users (id, username, full_name, password_hash, role, active, created_at) VALUES (3,'other','Other Intern','x','intern',1,'2026-01-01')")
            db.execute("INSERT INTO users (id, username, full_name, password_hash, role, active, created_at) VALUES (5,'executive','Executive User','x','executive',1,'2026-01-01')")
            db.execute(
                "INSERT INTO meetings (id,title,meeting_date,start_time,end_time,location,attendees,agenda,notes,status,created_by,created_at,is_startup,investor,pitch_deck_link,nda_required) "
                "VALUES (11,'Confidential pitch','2026-12-10','10:00','11:00','Room 1','','Demo','Private founder notes','Scheduled',1,'2026-12-01',1,'Northstar Ventures','https://example.com/deck',1)"
            )
            db.execute("INSERT INTO meeting_attendees (meeting_id,user_id,email,role) VALUES (11,1,NULL,'Admin')")
            db.execute("INSERT INTO meeting_attendees (meeting_id,user_id,email,role) VALUES (11,2,NULL,'Intern')")
            db.execute("INSERT INTO meeting_attendees (meeting_id,user_id,email,role) VALUES (11,NULL,'founder@example.com','External')")
            db.execute("INSERT INTO startups (id,name,sector,stage,founder_name,founder_email,status,summary,created_by,created_at) VALUES (31,'Northstar Labs','ClimateTech','MVP','Founder One','founder@example.com','Active','Clean energy prototype',1,'2026-12-01')")
            db.execute("INSERT INTO users (id, username, full_name, password_hash, role, active, created_at, startup_id) VALUES (4,'founder','Founder One','x','founder',1,'2026-12-01',31)")
            db.execute("UPDATE office_settings SET latitude=28.6139, longitude=77.2090, radius_m=150, max_accuracy_m=100 WHERE id=1")
            db.execute("UPDATE meetings SET startup_id=31 WHERE id=11")
            db.execute("INSERT INTO startup_milestones (id,startup_id,title,due_date,status,created_at,updated_at) VALUES (41,31,'Complete MVP','2026-12-20','In Progress','2026-12-01','2026-12-01')")
            db.execute(
                "INSERT INTO meetings (id,title,meeting_date,start_time,end_time,agenda,notes,status,created_by,created_at,is_startup) "
                "VALUES (12,'Internal sync','2026-12-10','12:00','12:30','Weekly updates','Team notes','Scheduled',1,'2026-12-01',0)"
            )
            db.execute("INSERT INTO tasks (title,description,assignee_id,due_date,priority,status,created_by,created_at,updated_at,meeting_id) VALUES ('Prepare demo','Prepare the prototype demo',2,'2026-12-09','Normal','Not Started',1,'2026-12-01','2026-12-01',11)")
            db.execute("INSERT INTO meeting_attachments (id,meeting_id,upload_name,stored_name,created_at) VALUES (21,11,'deck-notes.pdf','deck-notes.pdf','2026-12-01')")
        officeflow.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        (officeflow.UPLOAD_DIR / "deck-notes.pdf").write_bytes(b"test attachment")
        self.admin = self.login_as(1)
        self.invited = self.login_as(2)
        self.other = self.login_as(3)
        self.founder = self.login_as(4)
        self.executive = self.login_as(5)

    def login_as(self, user_id):
        """Create a test client with the same versioned session used in production."""
        client = officeflow.app.test_client()
        with officeflow.db_session() as db:
            user = db.execute(
                "SELECT session_version FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        if user is None:
            raise AssertionError(f"Test user {user_id} does not exist")

        with client.session_transaction() as session:
            session["user_id"] = user_id
            session["session_version"] = user["session_version"]
            session["_csrf_token"] = "test-csrf"
        return client



    def test_admin_can_create_manual_task_assignee_without_officeflow_account(self):
        form = self.admin.get("/tasks/new")
        self.assertEqual(form.status_code, 200)
        form_text = form.get_data(as_text=True)
        self.assertIn("Choose from OfficeFlow users", form_text)
        self.assertIn("Manually enter a person", form_text)
        response = self.admin.post("/tasks/new", data={
            "csrf_token": "test-csrf", "title": "Collect vendor quotations",
            "description": "Contact the listed vendor representative.", "assignee_mode": "manual",
            "manual_assignee_name": "Aarav Sharma", "manual_assignee_contact": "+91 98765 43210",
            "manual_assignee_department": "External Procurement Partner", "priority": "High",
        })
        self.assertEqual(response.status_code, 302)
        with officeflow.db_session() as db:
            task = db.execute("SELECT * FROM tasks WHERE title='Collect vendor quotations'").fetchone()
        self.assertIsNotNone(task)
        self.assertEqual(task["manual_assignee_name"], "Aarav Sharma")
        self.assertEqual(task["manual_assignee_contact"], "+91 98765 43210")
        self.assertEqual(task["manual_assignee_department"], "External Procurement Partner")
        board = self.admin.get("/tasks").get_data(as_text=True)
        self.assertIn("Aarav Sharma", board)
        details = self.admin.get(f"/tasks/{task['id']}").get_data(as_text=True)
        self.assertIn("+91 98765 43210", details)
        self.assertIn("External Procurement Partner", details)

        executive_response = self.executive.post("/tasks/new", data={
            "csrf_token": "test-csrf", "title": "Coordinate external photographer",
            "assignee_mode": "manual", "manual_assignee_name": "External Photographer",
            "manual_assignee_contact": "photo@example.com", "manual_assignee_department": "Creative Services",
        })
        self.assertEqual(executive_response.status_code, 302)
        executive_board = self.executive.get("/tasks").get_data(as_text=True)
        self.assertIn("External Photographer", executive_board)

    def test_meeting_action_item_supports_manual_person_details(self):
        response = self.admin.post("/meetings/12", data={
            "csrf_token": "test-csrf", "action": "add_action_item",
            "description": "Share the meeting minutes with the consultant.",
            "assignee_mode": "manual", "manual_assignee_name": "External Consultant",
            "manual_assignee_contact": "consultant@example.com", "manual_assignee_department": "Legal",
            "due_date": "2026-12-20",
        })
        self.assertEqual(response.status_code, 302)
        with officeflow.db_session() as db:
            task = db.execute("SELECT * FROM tasks WHERE manual_assignee_name='External Consultant'").fetchone()
        self.assertIsNotNone(task)
        self.assertEqual(task["meeting_id"], 12)
        self.assertEqual(task["manual_assignee_contact"], "consultant@example.com")
        self.assertEqual(task["manual_assignee_department"], "Legal")
        detail = self.admin.get("/meetings/12").get_data(as_text=True)
        self.assertIn("External Consultant", detail)

    def test_admin_can_directly_assign_inventory_to_manual_person_and_record_return(self):
        with officeflow.db_session() as db:
            cursor = db.execute(
                "INSERT INTO inventory_items (name, category, total_quantity, available_quantity, created_at, updated_at) "
                "VALUES ('Manual Recipient Test Laptop', 'IT', 4, 4, '2026-12-24', '2026-12-24') RETURNING id"
            )
            item_id = cursor.fetchone()["id"]

        response = self.admin.post("/inventory/assign", data={
            "csrf_token": "test-csrf", "item_id": str(item_id), "assignment_mode": "manual",
            "manual_user_name": "External IT Consultant", "manual_user_contact": "consultant@example.com",
            "manual_user_department": "Technology Support - Contract", "quantity": "2", "notes": "Temporary workstation",
        })
        self.assertEqual(response.status_code, 302)
        with officeflow.db_session() as db:
            assignment = db.execute(
                "SELECT * FROM inventory_assignments WHERE item_id=? AND manual_user_name=?",
                (item_id, "External IT Consultant"),
            ).fetchone()
            item = db.execute("SELECT available_quantity FROM inventory_items WHERE id=?", (item_id,)).fetchone()
        self.assertIsNotNone(assignment)
        self.assertEqual(assignment["manual_user_contact"], "consultant@example.com")
        self.assertEqual(assignment["manual_user_department"], "Technology Support - Contract")
        self.assertEqual(item["available_quantity"], 2)

        manager_page = self.admin.get("/inventory").get_data(as_text=True)
        self.assertIn("External IT Consultant", manager_page)
        self.assertIn("consultant@example.com", manager_page)
        self.assertIn("Technology Support - Contract", manager_page)

        returned = self.admin.post(
            f"/inventory/assignments/{assignment['id']}/return",
            data={"csrf_token": "test-csrf", "return_quantity": "2"},
        )
        self.assertEqual(returned.status_code, 302)
        with officeflow.db_session() as db:
            item = db.execute("SELECT available_quantity FROM inventory_items WHERE id=?", (item_id,)).fetchone()
            assignment = db.execute("SELECT returned_quantity FROM inventory_assignments WHERE id=?", (assignment["id"],)).fetchone()
        self.assertEqual(item["available_quantity"], 4)
        self.assertEqual(assignment["returned_quantity"], 2)

    def test_executive_uses_shared_staff_panel_without_admin_or_founder_privileges(self):
        panel = self.executive.get("/executive")
        self.assertEqual(panel.status_code, 200)
        self.assertIn("EXECUTIVE WORKSPACE", panel.get_data(as_text=True))
        self.assertEqual(self.executive.get("/my-attendance").status_code, 200)
        self.assertEqual(self.executive.get("/tasks").status_code, 200)
        self.assertEqual(self.executive.get("/meetings").status_code, 200)
        self.assertEqual(self.executive.get("/meetings/12").status_code, 200)  # Internal meetings are staff-visible.
        self.assertEqual(self.executive.get("/meetings/11").status_code, 404)  # Startup meeting not invited.
        self.assertEqual(self.executive.get("/admin").status_code, 403)
        self.assertEqual(self.executive.get("/founder").status_code, 403)
        self.assertEqual(self.executive.get("/mentor").status_code, 403)
        self.assertEqual(self.executive.get("/admin/executives").status_code, 403)

    def test_admin_can_create_and_disable_executive_accounts(self):
        created = self.admin.post("/admin/executives", data={
            "csrf_token": "test-csrf", "full_name": "New Executive",
            "username": "new-executive", "password": "temporary-pass-123",
        })
        self.assertEqual(created.status_code, 302)
        with officeflow.db_session() as db:
            user = db.execute("SELECT id, role, active FROM users WHERE username='new-executive'").fetchone()
        self.assertEqual(user["role"], "executive")
        self.assertEqual(user["active"], 1)
        disabled = self.admin.post(f"/admin/executives/{user['id']}/toggle", data={"csrf_token": "test-csrf"})
        self.assertEqual(disabled.status_code, 302)
        with officeflow.db_session() as db:
            active = db.execute("SELECT active FROM users WHERE id=?", (user["id"],)).fetchone()["active"]
        self.assertEqual(active, 0)

    def test_executive_can_check_in_and_is_redirected_to_executive_panel(self):
        today = officeflow.today_text()
        response = self.executive.post("/intern/check-in", data={
            "csrf_token": "test-csrf", "office_pin": daily_office_pin(officeflow.app.config["SECRET_KEY"], today),
            "latitude": "28.6139", "longitude": "77.2090", "accuracy": "10",
            "position_timestamp": str(time.time() * 1000),
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/executive"))
        with officeflow.db_session() as db:
            attendance = db.execute("SELECT * FROM attendance WHERE user_id=5 AND work_date=?", (today,)).fetchone()
        self.assertIsNotNone(attendance)
        self.assertEqual(attendance["location_verified"], 1)

    def test_admin_can_assign_task_to_executive_and_executive_can_update_it(self):
        form = self.admin.get("/tasks/new")
        self.assertEqual(form.status_code, 200)
        self.assertIn("Executive User", form.get_data(as_text=True))
        created = self.admin.post("/tasks/new", data={
            "csrf_token": "test-csrf", "title": "Executive task", "description": "Complete the event plan",
            "assignee_id": "5", "due_date": "2026-12-20", "priority": "High",
        })
        self.assertEqual(created.status_code, 302)
        with officeflow.db_session() as db:
            task = db.execute("SELECT id, assignee_id FROM tasks WHERE title='Executive task'").fetchone()
        self.assertEqual(task["assignee_id"], 5)
        updated = self.executive.post(f"/tasks/{task['id']}", data={"csrf_token": "test-csrf", "status": "In Progress"})
        self.assertEqual(updated.status_code, 302)
        with officeflow.db_session() as db:
            status = db.execute("SELECT status FROM tasks WHERE id=?", (task["id"],)).fetchone()["status"]
        self.assertEqual(status, "In Progress")

    def test_intern_dashboard_allows_first_party_geolocation_policy(self):
        response = self.invited.get("/intern")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("Permissions-Policy"), "geolocation=(self)")
        self.assertIn("getCurrentPosition", response.get_data(as_text=True))

    def test_intern_cannot_submit_founder_requirements_or_meeting_requests(self):
        requirement = self.invited.post("/founder/requirements", data={"csrf_token": "test-csrf", "title": "x", "description": "y"})
        meeting = self.invited.post("/founder/meeting-requests", data={"csrf_token": "test-csrf", "topic": "x", "preferred_date": "2026-12-15"})
        self.assertEqual(requirement.status_code, 403)
        self.assertEqual(meeting.status_code, 403)

    def test_founder_only_sees_own_startup_dashboard_and_startup_meetings(self):
        response = self.founder.get("/founder")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Northstar Labs", response.get_data(as_text=True))
        self.assertEqual(self.founder.get("/meetings/11").status_code, 200)
        self.assertEqual(self.founder.get("/meetings/12").status_code, 404)
        self.assertEqual(self.founder.get("/admin").status_code, 403)

    def test_founder_cannot_view_startup_confidential_notes_or_files(self):
        response = self.founder.get("/meetings/11")
        body = response.get_data(as_text=True)
        self.assertNotIn("Northstar Ventures", body)
        self.assertNotIn("Private founder notes", body)
        self.assertNotIn("deck-notes.pdf", body)

    def test_founder_can_update_only_own_startup_milestones(self):
        response = self.founder.post("/founder/milestones/41", data={
            "csrf_token": "test-csrf", "status": "Completed", "evidence_url": "https://example.com/evidence"
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        with officeflow.db_session() as db:
            status = db.execute("SELECT status FROM startup_milestones WHERE id=41").fetchone()["status"]
        self.assertEqual(status, "Completed")


    def test_founder_can_submit_requirement_and_admin_can_respond(self):
        response = self.founder.post("/founder/requirements", data={
            "csrf_token": "test-csrf", "category": "Technical", "title": "Need prototype testing",
            "description": "We need help arranging a user test for our prototype.", "priority": "High",
        })
        self.assertEqual(response.status_code, 302)
        with officeflow.db_session() as db:
            row = db.execute("SELECT * FROM startup_requirements WHERE startup_id=31").fetchone()
        self.assertIsNotNone(row)
        admin_page = self.admin.get("/admin/startup-requests")
        self.assertEqual(admin_page.status_code, 200)
        self.assertIn("Need prototype testing", admin_page.get_data(as_text=True))
        reviewed = self.admin.post("/admin/startup-requests", data={
            "csrf_token": "test-csrf", "action": "requirement", "request_id": str(row["id"]),
            "status": "In Review", "admin_response": "We will connect you with the product mentor.",
        })
        self.assertEqual(reviewed.status_code, 302)
        founder_page = self.founder.get("/founder")
        self.assertIn("We will connect you with the product mentor.", founder_page.get_data(as_text=True))

    def test_founder_can_request_meeting_and_admin_can_schedule_from_request(self):
        response = self.founder.post("/founder/meeting-requests", data={
            "csrf_token": "test-csrf", "topic": "Prototype review", "preferred_date": "2026-12-15",
            "preferred_time": "10:30", "message": "Please review our demo.",
        })
        self.assertEqual(response.status_code, 302)
        with officeflow.db_session() as db:
            row = db.execute("SELECT * FROM startup_meeting_requests WHERE startup_id=31").fetchone()
        self.assertIsNotNone(row)
        prefill = self.admin.get(f"/meetings/new?startup_id=31&request_id={row['id']}")
        body = prefill.get_data(as_text=True)
        self.assertEqual(prefill.status_code, 200)
        self.assertIn("founder@example.com", body)
        created = self.admin.post("/meetings/new", data={
            "csrf_token": "test-csrf", "meeting_type": "STARTUP", "title": "Prototype review",
            "meeting_date": "2026-12-15", "start_time": "10:30", "end_time": "11:30",
            "location": "https://meet.google.com/abc-defg-hij", "agenda": "Please review our demo.",
            "startup_id": "31", "meeting_request_id": str(row["id"]), "external_emails": "founder@example.com",
        })
        self.assertEqual(created.status_code, 302)
        with officeflow.db_session() as db:
            request_row = db.execute("SELECT status, scheduled_meeting_id FROM startup_meeting_requests WHERE id=?", (row["id"],)).fetchone()
            external = db.execute("SELECT email FROM meeting_attendees WHERE meeting_id=? AND email='founder@example.com'", (request_row["scheduled_meeting_id"],)).fetchone()
        self.assertEqual(request_row["status"], "Meeting Scheduled")
        self.assertIsNotNone(external)

    def test_admin_can_create_and_assign_mentor_to_startup(self):
        created = self.admin.post("/admin/mentors", data={
            "csrf_token": "test-csrf", "full_name": "Startup Mentor", "username": "mentor@example.com",
            "password": "mentor-password-123",
        })
        self.assertEqual(created.status_code, 302)
        with officeflow.db_session() as db:
            mentor = db.execute("SELECT id FROM users WHERE username='mentor@example.com' AND role='mentor'").fetchone()
        self.assertIsNotNone(mentor)
        assigned = self.admin.post("/admin/startups/31", data={
            "csrf_token": "test-csrf", "action": "update_profile", "name": "Northstar Labs",
            "founder_email": "founder@example.com", "status": "Active", "mentor_id": str(mentor["id"]),
        })
        self.assertEqual(assigned.status_code, 302)
        with officeflow.db_session() as db:
            startup = db.execute("SELECT mentor_id FROM startups WHERE id=31").fetchone()
        self.assertEqual(startup["mentor_id"], mentor["id"])
        mentor_client = self.login_as(mentor["id"])
        mentor_page = mentor_client.get("/mentor")
        self.assertEqual(mentor_page.status_code, 200)
        self.assertIn("Northstar Labs", mentor_page.get_data(as_text=True))
        self.assertEqual(mentor_client.get("/admin/startups/31").status_code, 403)

    def test_founder_cannot_use_intern_attendance_routes(self):
        self.assertEqual(self.founder.post("/intern/check-in", data={"csrf_token": "test-csrf"}).status_code, 403)

    def test_intern_checkin_requires_office_geofence_and_daily_pin(self):
        now_ms = str(time.time() * 1000)
        common = {
            "csrf_token": "test-csrf",
            "latitude": "28.6139", "longitude": "77.2090", "accuracy": "12",
            "position_timestamp": now_ms,
            "office_pin": daily_office_pin(officeflow.app.config["SECRET_KEY"], officeflow.today_text()),
        }
        response = self.invited.post("/intern/check-in", data=common, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        with officeflow.db_session() as db:
            row = db.execute("SELECT location_verified, distance_m, accuracy_m FROM attendance WHERE user_id=2 AND work_date=?", (officeflow.today_text(),)).fetchone()
        self.assertEqual(row["location_verified"], 1)
        self.assertEqual(row["distance_m"], 0.0)

    def test_intern_checkin_rejects_location_outside_office(self):
        payload = {
            "csrf_token": "test-csrf", "latitude": "28.6200", "longitude": "77.2090", "accuracy": "12",
            "position_timestamp": str(time.time() * 1000),
            "office_pin": daily_office_pin(officeflow.app.config["SECRET_KEY"], officeflow.today_text()),
        }
        self.invited.post("/intern/check-in", data=payload, follow_redirects=True)
        with officeflow.db_session() as db:
            row = db.execute("SELECT id FROM attendance WHERE user_id=2 AND work_date=?", (officeflow.today_text(),)).fetchone()
        self.assertIsNone(row)

    def test_startup_meeting_is_hidden_from_uninvited_intern(self):
        response = self.other.get("/meetings/11")
        self.assertEqual(response.status_code, 404)

    def test_startup_attendee_sees_basic_details_but_not_confidential_fields(self):
        response = self.invited.get("/meetings/11")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Confidential pitch", body)
        self.assertIn("Prepare the prototype demo", body)
        self.assertNotIn("Northstar Ventures", body)
        self.assertNotIn("Private founder notes", body)
        self.assertNotIn("deck-notes.pdf", body)

    def test_admin_can_view_startup_sensitive_details(self):
        response = self.admin.get("/meetings/11")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Northstar Ventures", body)
        self.assertIn("Private founder notes", body)
        self.assertIn("deck-notes.pdf", body)

    def test_external_attachment_route_is_not_available_to_internal_attendee(self):
        response = self.invited.get("/meetings/attachments/21")
        self.assertEqual(response.status_code, 404)
        admin_response = self.admin.get("/meetings/attachments/21")
        self.assertEqual(admin_response.status_code, 200)

    def test_startup_invite_has_external_email_and_30_minute_alarm(self):
        response = self.admin.get("/meetings/11/calendar.ics")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("founder@example.com", body)
        self.assertIn("TRIGGER:-PT30M", body)
        self.assertIn("CLASS:CONFIDENTIAL", body)
        self.assertIn("METHOD:REQUEST", body)

    def test_only_internal_invitees_can_check_in_to_startup_meeting(self):
        denied = self.other.post("/meetings/11/check-in", data={"csrf_token": "test-csrf"})
        self.assertEqual(denied.status_code, 404)
        allowed = self.invited.post("/meetings/11/check-in", data={"csrf_token": "test-csrf"})
        self.assertEqual(allowed.status_code, 302)
        with officeflow.db_session() as db:
            record = db.execute("SELECT * FROM meeting_attendance WHERE meeting_id=11 AND user_id=2").fetchone()
        self.assertIsNotNone(record)

    def test_all_staff_can_view_internal_meeting(self):
        self.assertEqual(self.other.get("/meetings/12").status_code, 200)


    def test_meeting_list_only_shows_startups_to_admins_and_invitees(self):
        other_body = self.other.get("/meetings?type=all").get_data(as_text=True)
        self.assertIn("Internal sync", other_body)
        self.assertNotIn("Confidential pitch", other_body)
        invited_body = self.invited.get("/meetings?type=startup").get_data(as_text=True)
        self.assertIn("Confidential pitch", invited_body)

    def test_action_item_rejects_nonexistent_assignee(self):
        response = self.admin.post("/meetings/11", data={
            "csrf_token": "test-csrf", "action": "add_action_item",
            "description": "Do not save", "assignee_id": "99999", "due_date": "2026-12-12",
        })
        self.assertEqual(response.status_code, 302)
        with officeflow.db_session() as db:
            count = db.execute("SELECT COUNT(*) AS n FROM tasks WHERE meeting_id=11 AND title='Do not save'").fetchone()["n"]
        self.assertEqual(count, 0)

    def test_admin_can_delete_meeting_and_linked_tasks_are_unlinked(self):
        response = self.admin.post("/meetings/11", data={"csrf_token": "test-csrf", "action": "delete_meeting"})
        self.assertEqual(response.status_code, 302)
        with officeflow.db_session() as db:
            meeting = db.execute("SELECT id FROM meetings WHERE id=11").fetchone()
            task = db.execute("SELECT meeting_id FROM tasks WHERE title='Prepare demo'").fetchone()
        self.assertIsNone(meeting)
        self.assertIsNone(task["meeting_id"])

    def test_intern_cannot_export_confidential_meetings(self):
        response = self.invited.get("/admin/exports/meetings.csv")
        self.assertEqual(response.status_code, 403)

    def test_admin_meeting_export_contains_type_and_private_startup_columns(self):
        response = self.admin.get("/admin/exports/meetings.csv")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Type", body)
        self.assertIn("Investor", body)
        self.assertIn("Northstar Ventures", body)
        self.assertIn("STARTUP", body)
        self.assertIn("INTERNAL", body)

    def test_startup_directory_and_profile_are_admin_only(self):
        self.assertEqual(self.admin.get("/admin/startups").status_code, 200)
        self.assertEqual(self.invited.get("/admin/startups").status_code, 403)
        response = self.admin.get("/admin/startups/31")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Northstar Labs", body)
        self.assertIn("Complete MVP", body)

    def test_startup_milestone_status_update(self):
        response = self.admin.post("/admin/startups/31/milestones/41", data={"csrf_token": "test-csrf", "status": "Completed"})
        self.assertEqual(response.status_code, 302)
        with officeflow.db_session() as db:
            status = db.execute("SELECT status FROM startup_milestones WHERE id=41").fetchone()["status"]
        self.assertEqual(status, "Completed")

    def test_meeting_link_is_rendered_as_join_button(self):
        with officeflow.db_session() as db:
            db.execute("UPDATE meetings SET location='https://meet.google.com/abc-defg-hij' WHERE id=12")
        response = self.admin.get("/meetings/12")
        body = response.get_data(as_text=True)
        self.assertIn("Join meeting", body)
        self.assertIn("Copy link", body)

    def test_task_can_be_linked_to_startup(self):
        response = self.admin.post("/tasks/new", data={
            "csrf_token": "test-csrf", "title": "Prepare startup demo", "description": "Demo deck",
            "assignee_id": "2", "due_date": "2026-12-15", "priority": "High", "startup_id": "31",
        })
        self.assertEqual(response.status_code, 302)
        with officeflow.db_session() as db:
            task = db.execute("SELECT startup_id FROM tasks WHERE title='Prepare startup demo'").fetchone()
        self.assertEqual(task["startup_id"], 31)


if __name__ == "__main__":
    unittest.main()
