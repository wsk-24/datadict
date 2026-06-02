# DataDict Generator — Web App

## Setup

```bash
cd datadict
pip install -r requirements.txt
python app.py
```

Open: http://localhost:5000

## Features
- Real-time scan log via WebSocket (Socket.IO)
- Toggle: row count, FK references, indexes, sample data
- Live progress bar per table
- Results table with search/filter
- One-click `.xlsx` download with full styling
- Color-coded Excel sheets (green=columns, blue=FK, amber=indexes)
