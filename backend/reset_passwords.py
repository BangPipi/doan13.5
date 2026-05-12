
import sys
import os
sys.path.append(os.getcwd())

from app.db import get_conn, hash_password

def reset_passwords():
    print("Resetting passwords...")
    conn = get_conn()
    cur = conn.cursor()
    
    p_hash = hash_password('123')
    
    users = ['leader@test.com', 'member@test.com', 'baoht.22it@vku.udn.vn', 'banghc.22it@vku.udn.vn']
    for email in users:
        cur.execute("UPDATE users SET password_hash=? WHERE email=?", (p_hash, email))
        if cur.rowcount > 0:
            print(f"Updated password for {email} to '123'")
        else:
            print(f"User {email} not found, creating it...")
            # Optional: Create if missing, but better to just warn
            # Let's just create them to be helpful
            name = email.split('@')[0].capitalize()
            role = 'leader' if 'leader' in email else 'member'
            cur.execute("INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, ?)", 
                        (name, email, p_hash, role))
            print(f"Created user {email} with password '123'")

    conn.commit()
    conn.close()
    print("Done.")

if __name__ == "__main__":
    reset_passwords()
