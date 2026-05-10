from flask import Flask, render_template, request, redirect, url_for, session, flash
import pyodbc
from datetime import datetime
import csv
from io import StringIO
from flask import make_response
import os
from dotenv import load_dotenv
from twilio.rest import Client

app = Flask(__name__)
app.secret_key = 'smartkharch_secure_key_123'

DB_DRIVER = '{ODBC Driver 17 for SQL Server}'
DB_SERVER = 'localhost\\SQLEXPRESS'
DB_NAME = 'SmartKharch'

load_dotenv()

TWILIO_SID   = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_TOKEN = os.getenv("TWILIO_AUTH_TOKEN")
TWILIO_FROM  = os.getenv("TWILIO_FROM")
TWILIO_TO    = os.getenv("TWILIO_TO")

def send_whatsapp_alert(category_name, spent, budget, user_phone):
    try:
        client = Client(TWILIO_SID, TWILIO_TOKEN)
        client.messages.create(
            from_=TWILIO_FROM,
            to=f"whatsapp:{user_phone}",
            body=(
                f"🚨 *SmartKharch Budget Alert!*\n\n"
                f"Category: *{category_name}*\n"
                f"Budget: Rs {budget:,.0f}\n"
                f"Spent:  Rs {spent:,.0f}\n"
                f"Exceeded by: Rs {spent - budget:,.0f}\n\n"
                f"Apni spending check karo! 💸"
            )
        )
    except Exception as e:
        print(f"WhatsApp alert error: {e}")

def get_db_connection():
    conn_str = f'DRIVER={DB_DRIVER};SERVER={DB_SERVER};DATABASE={DB_NAME};Trusted_Connection=yes;'
    return pyodbc.connect(conn_str)

@app.route('/')
def home():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT user_id, name, password_hash FROM Users WHERE email = ?", (email,))
            user = cursor.fetchone()
            if user and user.password_hash == password:
                session['user_id'] = user.user_id
                session['name'] = user.name
                return redirect(url_for('dashboard'))
            else:
                flash('Invalid email or password.', 'error')
        except Exception as e:
            flash(f'Database error: {str(e)}', 'error')
        finally:
            if 'conn' in locals(): conn.close()
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form['name']
        email = request.form['email']
        password = request.form['password']
        currency = request.form.get('currency', 'PKR')
        phone = request.form.get('phone', '')
        cursor.execute(
            "INSERT INTO Users (name, email, password_hash, currency, phone) VALUES (?, ?, ?, ?, ?)",
            (name, email, password, currency, phone)
        )
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("INSERT INTO Users (name, email, password_hash, currency) VALUES (?, ?, ?, ?)",
                           (name, email, password, currency))
            conn.commit()
            flash('Registration successful! Please log in.', 'success')
            return redirect(url_for('login'))
        except pyodbc.IntegrityError:
            flash('Email already exists.', 'error')
        except Exception as e:
            flash(f'Database error: {str(e)}', 'error')
        finally:
            if 'conn' in locals(): conn.close()
    return render_template('register.html')

@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    user_id = session['user_id']
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    filter_type = request.args.get('filter_type')

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT category_id, name, type FROM Categories")
        categories = cursor.fetchall()

        cursor.execute("""
            SELECT TOP 1 total_income, total_expense, smartkharch_score,
                         (total_income - total_expense) AS savings, month_year
            FROM Monthly_Summary WHERE user_id = ? ORDER BY month_year DESC
        """, (user_id,))
        summary = cursor.fetchone()

        cursor.execute("""
            SELECT c.name AS category, a.alert_type, a.message, a.triggered_at
            FROM Alerts a JOIN Categories c ON a.category_id = c.category_id
            WHERE a.user_id = ? AND a.is_read = 0 ORDER BY a.triggered_at DESC
        """, (user_id,))
        alerts = cursor.fetchall()

        cursor.execute("""
            SELECT c.name, SUM(t.amount)
            FROM Transactions t JOIN Categories c ON t.category_id = c.category_id
            WHERE t.user_id = ? AND t.type = 'expense'
            GROUP BY c.name
        """, (user_id,))
        chart_data_raw = cursor.fetchall()
        chart_labels = [row[0] for row in chart_data_raw]
        chart_values = [float(row[1]) for row in chart_data_raw]

        budget_data = []
        if summary:
            cursor.execute("""
                SELECT c.name AS category, b.limit_amount AS budget,
                       ISNULL(SUM(t.amount), 0) AS spent
                FROM Budgets b
                JOIN Categories c ON b.category_id = c.category_id
                LEFT JOIN Transactions t
                    ON t.user_id = b.user_id
                    AND t.category_id = b.category_id
                    AND t.type = 'expense'
                    AND FORMAT(t.date, 'yyyy-MM') = b.month_year
                WHERE b.user_id = ? AND b.month_year = ?
                GROUP BY c.name, b.limit_amount
                ORDER BY spent DESC
            """, (user_id, summary.month_year))
            budget_data = cursor.fetchall()

        query = """
            SELECT t.transaction_id, c.name AS category, t.amount, t.type,
                   t.date, t.notes, t.is_recurring
            FROM Transactions t JOIN Categories c ON t.category_id = c.category_id
            WHERE t.user_id = ?
        """
        params = [user_id]
        if start_date:
            query += " AND t.date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND t.date <= ?"
            params.append(end_date)
        if filter_type and filter_type in ['income', 'expense']:
            query += " AND t.type = ?"
            params.append(filter_type)
        query += " ORDER BY t.date DESC"
        cursor.execute(query, params)
        transactions = cursor.fetchall()

    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        summary, transactions, categories, alerts, budget_data = None, [], [], [], []
        chart_labels, chart_values = [], []
    finally:
        if 'conn' in locals(): conn.close()

    return render_template('dashboard.html',
                           name=session.get('name'),
                           summary=summary,
                           transactions=transactions,
                           categories=categories,
                           alerts=alerts,
                           budget_data=budget_data,
                           chart_labels=chart_labels,
                           chart_values=chart_values)
@app.route('/add_transaction', methods=['POST'])
def add_transaction():
    if 'user_id' not in session: return redirect(url_for('login'))
    is_recurring = 1 if request.form.get('is_recurring') else 0
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("{CALL sp_AddTransaction (?, ?, ?, ?, ?, ?, ?)}", (
            session['user_id'], request.form['category_id'], request.form['amount'],
            request.form['type'], request.form['date'], request.form['notes'], is_recurring
        ))
        conn.commit()

        if request.form['type'] == 'expense':
            cat_id    = request.form['category_id']
            txn_date  = request.form['date']
            month_str = txn_date[:7]

            # user ka phone fetch karo
            cursor.execute("SELECT phone FROM Users WHERE user_id = ?", (session['user_id'],))
            user_row   = cursor.fetchone()
            user_phone = user_row[0] if user_row and user_row[0] else None

            cursor.execute("""
                SELECT b.limit_amount, c.name,
                       ISNULL(SUM(t.amount), 0) AS total_spent
                FROM Budgets b
                JOIN Categories c ON b.category_id = c.category_id
                LEFT JOIN Transactions t
                    ON t.user_id = b.user_id
                    AND t.category_id = b.category_id
                    AND t.type = 'expense'
                    AND FORMAT(t.date, 'yyyy-MM') = b.month_year
                WHERE b.user_id = ? AND b.category_id = ? AND b.month_year = ?
                GROUP BY b.limit_amount, c.name
            """, (session['user_id'], cat_id, month_str))
            budget_row = cursor.fetchone()

            if budget_row and user_phone:
                budget_limit = float(budget_row[0])
                cat_name     = budget_row[1]
                total_spent  = float(budget_row[2])
                if total_spent > budget_limit:
                    send_whatsapp_alert(cat_name, total_spent, budget_limit, user_phone)

        flash('Transaction added!', 'success')
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
    finally:
        if 'conn' in locals(): conn.close()
    return redirect(url_for('dashboard'))

@app.route('/delete_transaction/<int:txn_id>')
def delete_transaction(txn_id):
    if 'user_id' not in session: return redirect(url_for('login'))
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM Transactions WHERE transaction_id = ? AND user_id = ?",
                       (txn_id, session['user_id']))
        conn.commit()
        flash('Transaction deleted.', 'success')
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
    finally:
        if 'conn' in locals(): conn.close()
    return redirect(url_for('dashboard'))

@app.route('/set_budget', methods=['POST'])
def set_budget():
    if 'user_id' not in session: return redirect(url_for('login'))
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT budget_id FROM Budgets WHERE user_id=? AND category_id=? AND month_year=?",
                       (session['user_id'], request.form['category_id'], request.form['month_year']))
        if cursor.fetchone():
            cursor.execute("UPDATE Budgets SET limit_amount=? WHERE user_id=? AND category_id=? AND month_year=?",
                           (request.form['amount'], session['user_id'], request.form['category_id'], request.form['month_year']))
        else:
            cursor.execute("INSERT INTO Budgets (user_id, category_id, month_year, limit_amount) VALUES (?, ?, ?, ?)",
                           (session['user_id'], request.form['category_id'], request.form['month_year'], request.form['amount']))
        conn.commit()
        flash('Budget saved!', 'success')
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
    finally:
        if 'conn' in locals(): conn.close()
    return redirect(url_for('dashboard'))

@app.route('/export')
def export_csv():
    if 'user_id' not in session: return redirect(url_for('login'))
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT t.date, c.name, t.type, t.amount, t.notes
            FROM Transactions t JOIN Categories c ON t.category_id = c.category_id
            WHERE t.user_id = ? ORDER BY t.date DESC
        """, (session['user_id'],))
        rows = cursor.fetchall()
        si = StringIO()
        cw = csv.writer(si)
        cw.writerow(['Date', 'Category', 'Type', 'Amount (Rs)', 'Notes'])
        for r in rows:
            cw.writerow([r.date.strftime('%Y-%m-%d'), r[1], r.type.capitalize(), float(r.amount), r.notes])
        output = make_response(si.getvalue())
        output.headers["Content-Disposition"] = "attachment; filename=SmartKharch_Report.csv"
        output.headers["Content-type"] = "text/csv"
        return output
    except Exception as e:
        flash(f'Export error: {str(e)}', 'error')
        return redirect(url_for('dashboard'))
    finally:
        if 'conn' in locals(): conn.close()

@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out.', 'success')
    return redirect(url_for('login'))

if __name__ == '__main__':
    app.run(debug=True)