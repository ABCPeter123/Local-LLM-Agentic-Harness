"""Build a self-contained stock dashboard from the latest available daily closes."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
from pathlib import Path
import sys
import webbrowser

from jarvis_dashboard_builder import render_series

STOCKS = ['AAPL', 'TSLA', 'GOOGL', 'NVDA', 'MSFT', 'AMZN']
DEFAULT_OUTPUT = Path('jarvis-dashboards/stock-market.html')


def fetch_stock_data(symbols=STOCKS):
    import yfinance as yf

    def fetch(symbol):
        history = yf.Ticker(symbol).history(period='1mo', auto_adjust=False, timeout=15)
        if history.empty or 'Close' not in history:
            raise ValueError('No closing prices returned')
        close = history['Close'].dropna()
        if len(close) < 2:
            raise ValueError('Not enough closing prices')
        return close

    data = {}
    with ThreadPoolExecutor(max_workers=min(4, len(symbols))) as pool:
        futures = {pool.submit(fetch, symbol): symbol for symbol in symbols}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                data[symbol] = future.result()
            except Exception as exc:
                print(f'{symbol}: {exc}', file=sys.stderr)
    if not data:
        raise RuntimeError('No stock prices were returned. Check the network and try again.')
    return {symbol: data[symbol] for symbol in symbols if symbol in data}


def create_dashboard(data=None):
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    if data is None:
        data = fetch_stock_data()
    symbols = list(data)
    if not symbols or len(symbols) > 6:
        raise ValueError('Provide between one and six symbols')
    fig = make_subplots(
        rows=3, cols=3,
        subplot_titles=[f'{symbol} price' for symbol in symbols] + ['Latest available closes'],
        specs=[[{'type': 'xy'} for _ in range(3)],
               [{'type': 'xy'} for _ in range(3)],
               [{'type': 'table', 'colspan': 3}, None, None]],
        row_heights=[.38, .38, .24], vertical_spacing=.09,
    )
    prices, changes, dates = [], [], []
    for i, symbol in enumerate(symbols):
        close = data[symbol].dropna()
        if len(close) < 2:
            raise ValueError(f'Not enough prices for {symbol}')
        row, col = i // 3 + 1, i % 3 + 1
        fig.add_trace(go.Scatter(x=list(close.index), y=list(close),
                                 mode='lines', name=symbol,
                                 line=dict(width=2, color='#f89a43')), row=row, col=col)
        latest, previous = float(close.iloc[-1]), float(close.iloc[-2])
        prices.append(f'{latest:.2f}')
        changes.append(f'{(latest / previous - 1) * 100:+.2f}%' if previous else 'N/A')
        dates.append(str(close.index[-1])[:10])
    fig.add_trace(go.Table(
        header=dict(values=['Symbol', 'Close', 'Daily change', 'Date'],
                    fill_color='#56321c', font=dict(color='white')),
        cells=dict(values=[symbols, prices, changes, dates],
                   fill_color='#23170f', font=dict(color='#f6e5d5'))),
        row=3, col=1)
    fig.update_layout(
        title=f'Stock market dashboard · {datetime.now():%Y-%m-%d}',
        template='plotly_dark', paper_bgcolor='#17100c', plot_bgcolor='#21150e',
        height=850, margin=dict(l=45, r=30, t=75, b=35), showlegend=False,
    )
    return fig


def render_stock_report(data):
    source = 'Daily closes for the past month · Yahoo Finance'
    missing = [symbol for symbol in STOCKS if symbol not in data]
    if missing:
        source += ' · Unavailable: ' + ', '.join(missing)
    charts = [
        {'title': symbol, 'labels': [str(date)[:10] for date in close.index],
         'values': [round(float(price), 2) for price in close], 'unit': 'USD'}
        for symbol, close in data.items()
    ]
    return render_series('Stock market dashboard', json.dumps({'charts': charts, 'source': source}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--show', action='store_true', help='Open the output in your browser')
    args = parser.parse_args()
    try:
        html = render_stock_report(fetch_stock_data())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(html, encoding='utf8')
        if args.show:
            webbrowser.open(args.output.resolve().as_uri())
        print(f'Dashboard saved to {args.output.resolve()}')
        return 0
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        print(f'Dashboard failed: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
