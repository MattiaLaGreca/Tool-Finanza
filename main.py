#!/usr/bin/env python3
"""
CLI entry point for Finance Tracker.
Ported from main.js to Python.

Usage:
    python main.py                          # Show help
    python main.py balance                  # Quick balance
    python main.py report                   # Full report
    python main.py add 2026-03-24 income ripetizioni 45.00 "Lezione"
    python main.py add-category income rip
    python main.py categories
    python main.py confirm 217
    python main.py last 5
    python main.py remove 42
    python main.py update-portfolio bitpanda 1500
"""

import sys
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent))

from finance_tracker import FinanceTracker


def main():
    """CLI entry point."""
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    tracker = FinanceTracker()
    
    args = sys.argv[1:]
    
    if not args:
        print(tracker.get_help())
        return
    
    command = args[0].lower().replace('-', '_')
    command_args = args[1:]
    
    # Dispatch table
    dispatch_table = {
        'add': {'min_args': 4},
        'add_category': {'min_args': 2},
        'balance': {'min_args': 0},
        'categories': {'min_args': 0},
        'confirm': {'min_args': 1},
        'last': {'min_args': 0},
        'remove': {'min_args': 1},
        'report': {'min_args': 0},
        'update_portfolio': {'min_args': 2},
        'help': {'min_args': 0},
    }
    
    handler = dispatch_table.get(command)
    
    if not handler:
        print(f'🦔 Errore: comando "/{args[0].lower()}" non riconosciuto')
        print('\n💡 Usa "python main.py" senza argomenti per vedere tutti i comandi')
        sys.exit(1)
    
    if len(command_args) < handler['min_args']:
        print(f'🦔 Errore: argomenti insufficienti per "/{args[0].lower()}"')
        sys.exit(1)
    
    # Get method and call
    method_name = f'cmd_{command}'
    method = getattr(tracker, method_name, None)
    
    if not method:
        print(f'🦔 Errore: comando "/{args[0].lower()}" non implementato')
        sys.exit(1)
    
    try:
        result = method(command_args)
        if hasattr(result, '__await__'):
            import asyncio
            result = asyncio.run(result)
        print(result)
    except Exception as e:
        print(f'🦔 Errore: {e}')
        sys.exit(1)


if __name__ == '__main__':
    main()
