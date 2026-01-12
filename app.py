import csv
from io import StringIO
from flask import Flask, render_template, request, redirect, url_for, session, jsonify, make_response
import mysql.connector
from datetime import datetime

app = Flask(__name__)
app.secret_key = 'super_secret_intern_key'
app.config['PERMANENT_SESSION_LIFETIME'] = 3600  # 1 hour session

# --- Database Config ---
DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': '',
    'database': 'euc_track',
    'pool_name': 'mypool',
    'pool_size': 5
}

def get_db_connection():
    try:
        return mysql.connector.connect(**DB_CONFIG)
    except mysql.connector.Error as err:
        print(f"Database connection error: {err}")
        return None

# --- Helper Functions ---
def get_dashboard_stats():
    """Get dashboard statistics"""
    conn = get_db_connection()
    if not conn:
        return 0, 0, 0, 0 # Return 4 zeros on error
    
    cursor = conn.cursor(dictionary=True)
    
    try:
        # 1. Total Assets
        cursor.execute("SELECT COUNT(*) as total FROM assets")
        total_assets = cursor.fetchone()['total']
        
        # 2. Portable Devices (Active Laptops)
        portable_models = (
            'E490', 'X390 Yoga', 'X13 Yoga', 'E14', 'L14', 
            'Surface Pro', 'Surface Laptop', 'Macbook'
        )
        format_strings = ','.join(['%s'] * len(portable_models))
        
        query_laptops = f"""
            SELECT COUNT(*) as laptops 
            FROM assets 
            WHERE model IN ({format_strings}) 
            AND status = 'Active'
        """
        cursor.execute(query_laptops, portable_models)
        total_laptops = cursor.fetchone()['laptops']

        # 3. In Repair Assets
        cursor.execute("SELECT COUNT(*) as in_repair FROM assets WHERE status = 'In Repair'")
        total_in_repair = cursor.fetchone()['in_repair']

        # 4. Total Employees (New!)
        cursor.execute("SELECT COUNT(DISTINCT emp_name) as total_emps FROM assets WHERE emp_name IS NOT NULL AND emp_name != ''")
        total_employees = cursor.fetchone()['total_emps']
        
        # Return all 4 stats
        return total_assets, total_laptops, total_in_repair, total_employees
        
    except mysql.connector.Error as err:
        print(f"Query error: {err}")
        return 0, 0, 0, 0
    finally:
        cursor.close()
        conn.close()

# --- LOGIN ROUTES ---
@app.route('/', methods=['GET', 'POST'])
def login():
    if 'loggedin' in session:
        return redirect(url_for('dashboard'))
    
    msg = ''
    if request.method == 'POST' and 'username' in request.form and 'password' in request.form:
        username = request.form['username'].strip()
        password = request.form['password']
        
        conn = get_db_connection()
        if conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute('SELECT * FROM users WHERE username = %s AND password = %s', (username, password))
            account = cursor.fetchone()
            cursor.close()
            conn.close()

            if account:
                session['loggedin'] = True
                session['id'] = account['id']
                session['username'] = account['username']
                session.permanent = True
                return redirect(url_for('dashboard'))
        
        msg = 'Invalid username or password!'
    
    return render_template('login.html', msg=msg)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# --- DASHBOARD ---
@app.route('/dashboard')
def dashboard():
    if 'loggedin' not in session:
        return redirect(url_for('login'))
    
    # UNPACK 4 VALUES HERE
    total_assets, total_laptops, total_in_repair, total_employees = get_dashboard_stats()
    
    return render_template('dashboard.html', 
                           total_assets=total_assets, 
                           total_laptops=total_laptops,
                           total_in_repair=total_in_repair,
                           total_employees=total_employees, # Pass 4th value to HTML
                           username=session['username'],
                           current_year=datetime.now().year)

# --- ASSET MANAGEMENT ---
# --- EXPORT REPORT ROUTE ---
@app.route('/export_csv')
def export_csv():
    if 'loggedin' not in session:
        return redirect(url_for('login'))

    conn = get_db_connection()
    if not conn:
        return "Database Error", 500

    cursor = conn.cursor(dictionary=True)
    try:
        # Fetch all assets
        cursor.execute("SELECT * FROM assets ORDER BY date_deploy DESC")
        assets = cursor.fetchall()

        # Create a CSV in memory
        si = StringIO()
        writer = csv.writer(si)
        
        # 1. Write the Header Row (The column names you want in Excel)
        writer.writerow(['Asset ID', 'Hostname', 'Serial No', 'Model', 'Employee Name', 'Date Deployed', 'Status'])

        # 2. Write the Data Rows
        for asset in assets:
            writer.writerow([
                asset['asset_id'],
                asset['hostname'],
                asset['sn_no'],
                asset['model'],
                asset['emp_name'],
                asset['date_deploy'],
                asset['status']
            ])

        # Prepare the response as a file download
        output = make_response(si.getvalue())
        output.headers["Content-Disposition"] = "attachment; filename=asset_report.csv"
        output.headers["Content-type"] = "text/csv"
        return output

    except Exception as e:
        return str(e)
    finally:
        cursor.close()
        conn.close()

@app.route('/assets')
def asset_list():
    if 'loggedin' not in session:
        return redirect(url_for('login'))
    return render_template('assets.html', username=session['username'])

# --- API ROUTES ---
@app.route('/api/assets', methods=['GET'])
def get_assets_api():
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'Database connection failed'}), 500
    
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM assets ORDER BY date_deploy DESC")
        data = cursor.fetchall()
        return jsonify(data)
    except mysql.connector.Error as err:
        return jsonify({'error': str(err)}), 500
    finally:
        cursor.close()
        conn.close()

@app.route('/api/assets', methods=['POST'])
def add_asset_api():
    data = request.get_json()
    
    # Validation
    if not data.get('asset_id') or not data.get('hostname'):
        return jsonify({'error': 'Asset ID and Hostname are required'}), 400
    
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'Database connection failed'}), 500
    
    cursor = conn.cursor()
    try:
        sql = """
        INSERT INTO assets (asset_id, sn_no, hostname, model, emp_id, emp_name, date_deploy, status) 
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """
        values = (
            data['asset_id'],
            data.get('sn_no', ''),
            data['hostname'],
            data.get('model', ''),
            data.get('emp_id', ''),
            data.get('emp_name', ''),
            data.get('date_deploy'),
            data.get('status', 'Active')
        )
        cursor.execute(sql, values)
        conn.commit()
        return jsonify({'message': 'Asset added successfully!'}), 201
    except mysql.connector.IntegrityError:
        return jsonify({'error': 'Asset ID already exists'}), 400
    except mysql.connector.Error as err:
        return jsonify({'error': str(err)}), 500
    finally:
        cursor.close()
        conn.close()

@app.route('/api/assets/<asset_id>', methods=['PUT'])
def update_asset(asset_id):
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'Database connection failed'}), 500

    data = request.get_json()
    
    sql = """
    UPDATE assets 
    SET hostname=%s, sn_no=%s, model=%s, emp_name=%s, date_deploy=%s, status=%s
    WHERE asset_id=%s
    """
    
    values = (
        data.get('hostname', ''),
        data.get('sn_no', ''),
        data.get('model', ''),
        data.get('emp_name', ''),
        data.get('date_deploy'),
        data.get('status', 'Active'),
        asset_id
    )

    cursor = conn.cursor()
    try:
        cursor.execute(sql, values)
        conn.commit()
        if cursor.rowcount == 0:
            return jsonify({'error': 'Asset not found'}), 404
        return jsonify({'message': 'Asset updated successfully!'}), 200
    except mysql.connector.Error as err:
        return jsonify({'error': str(err)}), 500
    finally:
        cursor.close()
        conn.close()

@app.route('/api/stats')
def get_stats():
    if 'loggedin' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    
    total_assets, total_laptops = get_dashboard_stats()
    return jsonify({
        'total_assets': total_assets,
        'total_laptops': total_laptops
    })

@app.route('/api/assets/<asset_id>', methods=['DELETE'])
def delete_asset(asset_id):
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'Database connection failed'}), 500

    cursor = conn.cursor()
    try:
        # Check if asset exists first
        cursor.execute("SELECT asset_id FROM assets WHERE asset_id = %s", (asset_id,))
        if not cursor.fetchone():
            return jsonify({'error': 'Asset not found'}), 404

        # Delete the asset
        cursor.execute("DELETE FROM assets WHERE asset_id = %s", (asset_id,))
        conn.commit()
        return jsonify({'message': 'Asset deleted successfully'}), 200
        
    except mysql.connector.Error as err:
        return jsonify({'error': str(err)}), 500
    finally:
        cursor.close()
        conn.close()

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)