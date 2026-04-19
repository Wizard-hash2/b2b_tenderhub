# B2B TenderHub (Simple RFQ + Quotes)
# file

![alt text](image.png)
![alt text](image-1.png)
![alt text](image-2.png)

## Isolation Rules

- Cassandra container: `cassandra-b2b`
- Cassandra host/port: `127.0.0.1:9043`
- Keyspace: `b2b_tenders`
- Flask port: `5100`

## Features

- Buyer and Supplier sign up/login
- Buyer posts RFQs
- Supplier browses open RFQs and submits one quote per RFQ
- Buyer reviews quotes and accepts/rejects
- Supplier sees quote statuses on their dashboard

## Quick Start

1. Ensure Cassandra is running:

```powershell
docker start cassandra-b2b
```

2. Create and activate a virtual environment (recommended):

```powershell
cd C:\Codes\B2B_TenderHub
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

3. Install dependencies:

```powershell
pip install -r requirements.txt
```

4. Run the app:

```powershell
$env:CASSANDRA_CONTACT_POINTS="127.0.0.1"
$env:CASSANDRA_PORT="9043"
$env:CASSANDRA_KEYSPACE="b2b_tenders"
$env:B2B_SECRET_KEY="replace-with-a-real-secret"
$env:B2B_APP_PORT="5100"
python app.py
```

5. Open:

- `http://127.0.0.1:5100`


