#!/bin/bash

# LoThone - Startup Script for Linux/Mac

# Get script directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Check if virtual environment exists
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
fi

# Activate virtual environment
echo "Activating virtual environment..."
source venv/bin/activate

# Install dependencies
echo "Installing dependencies..."
pip install -r requirements.txt

# Copy .env file if it doesn't exist
if [ ! -f ".env" ]; then
    echo "Creating .env file from template..."
    cp .env.example .env
fi

# Initialize database if it doesn't exist
if [ ! -f "LoThone.db" ]; then
    echo "Initializing database..."
    python -c "from database import init_db; init_db()"
fi

# Run the application
echo ""
echo "===================================="
echo "Starting LoThone..."
echo "===================================="
echo ""
echo "Default admin credentials:"
echo "  Username: admin"
echo "  Password: Check the terminal output above for the auto-generated temp password"
echo ""
echo "Open http://127.0.0.1:5000 in your browser"
echo ""

python app.py
