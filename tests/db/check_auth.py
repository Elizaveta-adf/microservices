from unittest import TestCase

import psycopg
from fastapi import HTTPException
from pydantic import ValidationError

from main import RegisterData, UserData, login, me, register, pwd_context


class Accounts(TestCase):
    def test_registration_login_and_me(self):
        data = {"email": "buyer@example.com", "password": "TestLogin123!"}
        with self.assertRaises(ValidationError):
            RegisterData(**data, role="admin")
        self.assertEqual(register(RegisterData(**data))["role"], "user")
        with self.assertRaises(HTTPException) as duplicate:
            register(RegisterData(**data))
        self.assertEqual(duplicate.exception.status_code, 400)
        with psycopg.connect() as conn:
            saved, = conn.execute("SELECT password_hash FROM users").fetchone()
        self.assertNotEqual(saved, data["password"])
        self.assertTrue(pwd_context.verify(data["password"], saved))
        with self.assertRaises(HTTPException) as denied:
            login(UserData(email=data["email"], password="invalid"))
        self.assertEqual(denied.exception.status_code, 401)
        token = login(UserData(**data))["access_token"]
        self.assertEqual(me("Bearer " + token), {"email": data["email"], "role": "user"})
