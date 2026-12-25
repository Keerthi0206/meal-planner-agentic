"""Set a new password for someone who forgot theirs: python reset_password.py"""
from getpass import getpass

from app import accounts, planner

if __name__ == "__main__":
    con = planner.connect()
    try:
        with con:
            accounts.set_password(con, input("Email of the account: "), getpass("New password (it stays hidden as you type): "))
        print("Done. Log in with the new password.")
    except planner.PlannerError as error:
        raise SystemExit(str(error))
    finally:
        con.close()
