from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify
from bson.objectid import ObjectId
from flask import Flask, render_template, request, redirect, url_for, flash, session
import os
import psycopg2
from pymongo import MongoClient
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps

# Load environment variables
load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY")

# --- Database Connections ---
def get_db_connection():
    conn = psycopg2.connect(
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT")
    )
    return conn

mongo_client = MongoClient(os.getenv("MONGO_URI"))
mongo_db = mongo_client.get_database()

# --- Routes ---
@app.route('/')
def home():
    return render_template('index.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        role = request.form['role']

        hashed_password = generate_password_hash(password)

        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s)",
                (username, hashed_password, role)
            )
            conn.commit()
            cur.close()
            conn.close()
            flash('Registration successful! Please login.', 'success')
            return redirect(url_for('login'))
        except psycopg2.IntegrityError:
            flash('Username already exists!', 'danger')
            return redirect(url_for('register'))
        except Exception as e:
            # It's often better to log the full error and show a generic message to the user
            print(f"Registration Error: {e}") 
            flash('An error occurred during registration.', 'danger')
            return redirect(url_for('register'))

    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT user_id, username, password_hash, role FROM users WHERE username = %s", (username,))
        user = cur.fetchone()
        cur.close()
        conn.close()

        if user and check_password_hash(user[2], password):
            session['user_id'] = user[0]
            session['username'] = user[1]
            session['role'] = user[3]
            flash('Login successful!', 'success')
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid username or password', 'danger')

    return render_template('login.html')

@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session:
        flash('Please login first.', 'warning')
        return redirect(url_for('login'))

    conn = get_db_connection()
    cur = conn.cursor()
    
    # Query 1: Stat Cards
    cur.execute("SELECT COUNT(sale_id), SUM(total_amount) FROM sales WHERE DATE(sale_date) = CURRENT_DATE")
    sale_data = cur.fetchone()
    sales_today = sale_data[0] or 0
    revenue_today = sale_data[1] or 0.0

    cur.execute("SELECT COUNT(medicine_id) FROM medicines")
    total_medicines = cur.fetchone()[0] or 0
    
    cur.execute("SELECT COUNT(supplier_id) FROM suppliers")
    total_suppliers = cur.fetchone()[0] or 0

    # Query 2: Expiring List (Limit 5 for dashboard)
    cur.execute("""
        SELECT m.name, b.batch_code, b.expiry_date, b.quantity
        FROM batches b JOIN medicines m ON b.medicine_id = m.medicine_id
        WHERE b.expiry_date BETWEEN CURRENT_DATE AND (CURRENT_DATE + INTERVAL '30 days')
        AND b.quantity > 0 ORDER BY b.expiry_date ASC LIMIT 5
    """)
    expiring_items = cur.fetchall()
    
    # Query 3: Recent Orders (Limit 5 for dashboard)
    cur.execute("""
        SELECT s.sale_id, s.customer_name, s.total_amount, u.username, s.sale_date
        FROM sales s JOIN users u ON s.user_id = u.user_id
        ORDER BY s.sale_date DESC LIMIT 5
    """)
    recent_sales = cur.fetchall()


    # --- NEW QUERY: Top Selling Medicines (Lifetime) ---
    cur.execute("""
        SELECT m.name, SUM(si.total_price) as total_revenue
        FROM sale_items si
        JOIN batches b ON si.batch_id = b.batch_id
        JOIN medicines m ON b.medicine_id = m.medicine_id
        GROUP BY m.name
        ORDER BY total_revenue DESC
        LIMIT 5
    """)
    top_medicines = cur.fetchall()
    # --------------------------------------------------

    cur.close()
    conn.close()

    # Pass all this new data to the template
    return render_template('dashboard.html',
                           sales_today=sales_today,
                           revenue_today=revenue_today,
                           total_medicines=total_medicines,
                           total_suppliers=total_suppliers,
                           expiring_items=expiring_items,
                           recent_sales=recent_sales,
                           top_medicines=top_medicines
                          )


@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out.', 'info')
    return redirect(url_for('login'))

@app.route('/add_supplier', methods=['GET', 'POST'])
def add_supplier():
    if 'user_id' not in session:
        flash('Please login first.', 'warning')
        return redirect(url_for('login'))

    if request.method == 'POST':
        name = request.form['name']
        contact = request.form['contact_person']
        phone = request.form['phone']
        email = request.form['email']
        address = request.form['address']

        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute(
                """INSERT INTO suppliers (name, contact_person, phone, email, address)
                   VALUES (%s, %s, %s, %s, %s)""",
                (name, contact, phone, email, address)
            )
            conn.commit()
            cur.close()
            conn.close()
            flash('Supplier added successfully!', 'success')
            return redirect(url_for('dashboard'))
        except Exception as e:
            print(f"Error: {e}")
            flash('Error adding supplier.', 'danger')

    return render_template('add_supplier.html')
   
@app.route('/add_medicine', methods=['GET', 'POST'])
def add_medicine():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    conn = get_db_connection()
    cur = conn.cursor()

    if request.method == 'POST':
        # 1. Get data from form
        name = request.form['name']
        generic_name = request.form['generic_name']
        category = request.form['category']
        manufacturer = request.form['manufacturer']
        supplier_id = request.form['supplier_id']
        
        # MongoDB specific data
        description = request.form['description']
        side_effects = request.form['side_effects']

        try:
            # 2. Insert into PostgreSQL FIRST
            cur.execute(
                """INSERT INTO medicines (name, generic_name, category, manufacturer, supplier_id)
                   VALUES (%s, %s, %s, %s, %s) RETURNING medicine_id""",
                (name, generic_name, category, manufacturer, supplier_id)
            )
            # Fetch the new ID generated by PostgreSQL
            new_med_id = cur.fetchone()[0]
            conn.commit()

            # 3. Insert extra details into MongoDB using the SAME ID
            mongo_db.medicine_details.insert_one({
                "medicine_id": new_med_id, # LINKING FIELD
                "description": description,
                "side_effects": side_effects,
            })

            flash('Medicine added successfully (Hybrid Save)!', 'success')
            return redirect(url_for('dashboard'))

        except Exception as e:
            conn.rollback()
            print(f"Error: {e}")
            flash(f'Error adding medicine: {e}', 'danger')

    # GET request: Fetch suppliers for the dropdown
    cur.execute("SELECT supplier_id, name FROM suppliers ORDER BY name")
    suppliers = cur.fetchall()
    cur.close()
    conn.close()

    return render_template('add_medicine.html', suppliers=suppliers)

@app.route('/medicines')
def view_medicines():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    conn = get_db_connection()
    cur = conn.cursor()
    # JOIN medicines with suppliers to get the supplier name
    cur.execute("""
        SELECT m.medicine_id, m.name, m.category, m.manufacturer, s.name 
        FROM medicines m
        JOIN suppliers s ON m.supplier_id = s.supplier_id
        ORDER BY m.name
    """)
    medicines = cur.fetchall()
    cur.close()
    conn.close()

    return render_template('medicines.html', medicines=medicines)

@app.route('/medicine/<int:med_id>')
def medicine_details(med_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    conn = get_db_connection()
    cur = conn.cursor()

    # 1. Fetch Core Data from PostgreSQL
    cur.execute("""
        SELECT m.*, s.name as supplier_name, s.phone as supplier_phone
        FROM medicines m
        JOIN suppliers s ON m.supplier_id = s.supplier_id
        WHERE m.medicine_id = %s
    """, (med_id,))
    med_pg = cur.fetchone()

    # 2. Fetch Batches for this medicine
    cur.execute("""
        SELECT batch_code, expiry_date, quantity, buy_price, sell_price
        FROM batches WHERE medicine_id = %s ORDER BY expiry_date ASC
    """, (med_id,))
    batches = cur.fetchall()
    
    cur.close()
    conn.close()

    if not med_pg:
        flash('Medicine not found.', 'danger')
        return redirect(url_for('view_medicines'))

    # 3. Fetch Extra Data from MongoDB
    med_mongo = mongo_db.medicine_details.find_one({"medicine_id": med_id})

    # 4. Render template with ALL data
    return render_template('medicine_details.html', med=med_pg, details=med_mongo, batches=batches)


# --- NEW ROUTE FOR ADDING BATCHES ---
@app.route('/add_batch/<int:med_id>', methods=['GET', 'POST'])
def add_batch(med_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    if request.method == 'POST':
        batch_code = request.form['batch_code']
        expiry_date = request.form['expiry_date']
        quantity = request.form['quantity']
        buy_price = request.form['buy_price']
        sell_price = request.form['sell_price']

        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute(
                """INSERT INTO batches (medicine_id, batch_code, expiry_date, quantity, buy_price, sell_price)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (med_id, batch_code, expiry_date, quantity, buy_price, sell_price)
            )
            conn.commit()
            cur.close()
            conn.close()
            flash('Stock batch added successfully!', 'success')
            return redirect(url_for('medicine_details', med_id=med_id))
        except psycopg2.IntegrityError:
             flash('Error: Batch code already exists for this medicine.', 'danger')
        except Exception as e:
             print(f"Error: {e}")
             flash('Error adding batch.', 'danger')

    return render_template('add_batch.html', med_id=med_id)

@app.route('/new_sale')
def new_sale():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    # Initialize cart in session if it doesn't exist
    if 'cart' not in session:
        session['cart'] = []

    conn = get_db_connection()
    cur = conn.cursor()
    # Fetch all batches that are IN-STOCK and NOT EXPIRED
    cur.execute("""
        SELECT b.batch_id, m.name, b.batch_code, b.expiry_date, b.quantity, b.sell_price
        FROM batches b
        JOIN medicines m ON b.medicine_id = m.medicine_id
        WHERE b.quantity > 0 AND b.expiry_date >= CURRENT_DATE
        ORDER BY m.name, b.expiry_date
    """)
    available_batches = cur.fetchall()
    cur.close()
    conn.close()

    # Calculate cart total
    cart_total = sum(item['quantity'] * item['sell_price'] for item in session['cart'])

    return render_template('new_sale.html', 
                           available_batches=available_batches, 
                           cart_items=session['cart'], 
                           cart_total=cart_total)


@app.route('/add_to_cart', methods=['POST'])
def add_to_cart():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    try:
        batch_id = int(request.form['batch_id'])
        quantity = int(request.form['quantity'])
        max_qty = int(request.form['max_qty'])
        
        # Basic validation
        if quantity <= 0 or quantity > max_qty:
            flash('Invalid quantity selected.', 'danger')
            return redirect(url_for('new_sale'))

        # Prepare cart item
        item = {
            "batch_id": batch_id,
            "med_name": request.form['med_name'],
            "batch_code": request.form['batch_code'],
            "quantity": quantity,
            "sell_price": float(request.form['sell_price'])
        }

        # Check if item is already in cart
        cart = session['cart']
        found = False
        for cart_item in cart:
            if cart_item['batch_id'] == batch_id:
                # Update quantity, but don't exceed max stock
                new_qty = cart_item['quantity'] + quantity
                if new_qty > max_qty:
                    flash(f'Cannot add more than {max_qty} (total stock).', 'danger')
                    found = True
                    break
                cart_item['quantity'] = new_qty
                found = True
                break
        
        if not found:
            cart.append(item)

        session['cart'] = cart # Re-save the session
        flash('Item added to cart.', 'success')

    except Exception as e:
        print(f"Error adding to cart: {e}")
        flash('Error adding item to cart.', 'danger')

    return redirect(url_for('new_sale'))


@app.route('/remove_from_cart/<int:batch_id>')
def remove_from_cart(batch_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    cart = session.get('cart', [])
    cart = [item for item in cart if item['batch_id'] != batch_id] # Rebuild list without item
    session['cart'] = cart
    flash('Item removed from cart.', 'info')
    
    return redirect(url_for('new_sale'))


# --- ADD THIS PLACEHOLDER ROUTE FOR NOW ---
@app.route('/checkout', methods=['POST'])
def checkout():
    if 'user_id' not in session or 'cart' not in session or not session['cart']:
        flash('Cart is empty or session expired.', 'warning')
        return redirect(url_for('new_sale'))

    cart = session['cart']
    customer_name = request.form.get('customer_name', 'Walk-in Customer')
    user_id = session['user_id']
    total_amount = sum(item['quantity'] * item['sell_price'] for item in cart)

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        # 1. Create a single 'sales' record
        cur.execute(
            """INSERT INTO sales (user_id, customer_name, total_amount)
               VALUES (%s, %s, %s) RETURNING sale_id""",
            (user_id, customer_name, total_amount)
        )
        sale_id = cur.fetchone()[0]

        # 2. Loop through cart and create 'sale_items' records
        for item in cart:
            cur.execute(
                """INSERT INTO sale_items (sale_id, batch_id, quantity, price_per_unit)
                   VALUES (%s, %s, %s, %s)""",
                (sale_id, item['batch_id'], item['quantity'], item['sell_price'])
            )
            # --- AT THIS POINT: The trigger 'trg_reduce_stock' in PostgreSQL
            # --- automatically runs and updates the 'batches' table quantity.
        
        # 3. If all items inserted, commit the transaction
        conn.commit()

        # 4. Clear the cart from the session
        sale_details = {
            "sale_id": sale_id,
            "customer_name": customer_name,
            "total": total_amount,
            "items": cart
        }
        session['cart'] = []
        session['last_sale'] = sale_details # Store for receipt page
        
        return redirect(url_for('sale_complete'))

    except Exception as e:
        conn.rollback() # IMPORTANT: If any part fails, undo all changes
        print(f"Checkout Error: {e}")
        flash(f'An error occurred during checkout: {e}', 'danger')
        return redirect(url_for('new_sale'))
    finally:
        cur.close()
        conn.close()


@app.route('/sale_complete')
def sale_complete():
    if 'last_sale' not in session:
        return redirect(url_for('dashboard'))
    
    # Get details from session to display on receipt page
    sale_details = session.pop('last_sale', None) 
    
    if not sale_details:
        return redirect(url_for('dashboard'))

    return render_template('sale_complete.html', 
                           sale_id=sale_details['sale_id'],
                           customer_name=sale_details['customer_name'],
                           total=sale_details['total'],
                           items=sale_details['items'])

@app.route('/api/monthly_sales')
def api_monthly_sales():
    if 'user_id' not in session:
        return jsonify(error="Not authorized"), 401

    conn = get_db_connection()
    cur = conn.cursor()
    # This query groups all sales by month for the current year
    cur.execute("""
        SELECT 
            TO_CHAR(sale_date, 'Mon') as month_name,
            EXTRACT(MONTH FROM sale_date) as month_num,
            SUM(total_amount) as total
        FROM sales
        WHERE EXTRACT(YEAR FROM sale_date) = EXTRACT(YEAR FROM CURRENT_DATE)
        GROUP BY 1, 2
        ORDER BY month_num;
    """)
    sales_data = cur.fetchall()
    cur.close()
    conn.close()

    # Format for Chart.js
    labels = [row[0] for row in sales_data]
    data = [float(row[2]) for row in sales_data]

    return jsonify(labels=labels, data=data)


@app.route('/api/daily_revenue_breakdown')
def api_daily_revenue_breakdown():
    if 'user_id' not in session:
        return jsonify(error="Not authorized"), 401
    
    conn = get_db_connection()
    cur = conn.cursor()
    # Simple query for today's total revenue
    cur.execute("""
        SELECT SUM(total_amount) 
        FROM sales 
        WHERE DATE(sale_date) = CURRENT_DATE
    """)
    revenue_today = cur.fetchone()[0] or 0.0
    cur.close()
    conn.close()

    # We'll create a simple donut chart: Revenue vs. a hypothetical 'Goal'
    # You can make this query more complex later (e.g., cash vs. card)
    data = [float(revenue_today), 5000.0] # [Actual, Goal]
    labels = ["Today's Earning", "Remaining Goal"]

    return jsonify(labels=labels, data=data)

# ------------------------------------


if __name__ == '__main__':
    app.run(debug=True)