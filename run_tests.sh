#!/bin/bash
set -e

echo "Energy Optimizer Test Suite"
echo "=========================="
echo ""

# Check dependencies
echo "Checking dependencies..."
if ! command -v python3 &> /dev/null; then
    echo "Error: Python 3 is required"
    exit 1
fi

if ! command -v kubectl &> /dev/null; then
    echo "Error: kubectl is required"
    exit 1
fi

# Install Python dependencies
echo "Installing Python dependencies..."
pip3 install --user requests pyyaml || true

# Run the comprehensive test
echo ""
echo "Starting comprehensive tests..."
python3 test_energy_optimizer.py "$@"
