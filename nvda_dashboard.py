"""NVIDIA (NVDA) Stock Movement Dashboard - Past 30 Days"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
import sys

# Fetch 30 days of data for NVDA
def fetch_nvda_data():
    import yfinance as yf
    
    # Fetch 30 days of data
    history = yf.Ticker('NVDA').history(period='30d', auto_adjust=False, timeout=15)
    
    if history.empty or 'Close' not in history:
        raise ValueError('No closing prices returned for NVDA')
    
    close = history['Close'].dropna()
    if len(close) < 2:
        raise ValueError('Not enough closing prices for NVDA')
    
    return close

def create_nvda_dashboard():
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    
    # Fetch data
    close = fetch_nvda_data()
    
    # Calculate daily changes
    daily_changes = []
    for i in range(1, len(close)):
        change = (close.iloc[i] / close.iloc[i-1] - 1) * 100
        daily_changes.append(change)
    
    # Prepare data for chart
    dates = [str(idx) for idx in close.index]
    prices = [float(p) for p in close]
    
    # Create figure
    fig = make_subplots(
        rows=2, cols=2,
        subplot_titles=[
            'NVDA Price Movement (30 Days)',
            'Daily Change (%)',
            'Price vs Date',
            'NVDA Statistics'
        ],
        specs=[[{"type": "scatter"}, {"type": "bar"}],
               [{"type": "scatter"}, {"type": "table"}]],
        row_heights=[.5, .5],
        vertical_spacing=.1,
    )
    
    # Add price chart
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=prices,
            mode='lines',
            name='NVDA Price',
            line=dict(width=3, color='#76b900'),
            fill='tozeroy',
            fillcolor='rgba(118, 185, 0, 0.1)'
        ),
        row=1, col=1
    )
    
    # Add daily changes bar chart
    fig.add_trace(
        go.Bar(
            x=dates[1:],
            y=daily_changes,
            name='Daily Change',
            marker_color='rgba(118, 185, 0, 0.8)',
            text=[f'{x:+.2f}%' for x in daily_changes],
            textposition='outside'
        ),
        row=1, col=2
    )
    
    # Add price vs date scatter
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=prices,
            mode='markers+lines',
            name='Price vs Date',
            line=dict(width=2, color='#76b900'),
            marker=dict(size=8, color='#76b900')
        ),
        row=2, col=1
    )
    
    # Calculate statistics
    latest_price = float(prices[-1])
    first_price = float(prices[0])
    total_change = ((latest_price / first_price) - 1) * 100
    avg_price = sum(prices) / len(prices)
    max_price = max(prices)
    min_price = min(prices)
    
    stats = {
        'Latest Price': f'{latest_price:.2f}',
        'First Price': f'{first_price:.2f}',
        'Total Change': f'{total_change:+.2f}%',
        'Average Price': f'{avg_price:.2f}',
        'High (30d)': f'{max_price:.2f}',
        'Low (30d)': f'{min_price:.2f}',
        'Days Tracked': str(len(prices)),
        'Data Period': f'{close.index[0].strftime("%Y-%m-%d")} to {close.index[-1].strftime("%Y-%m-%d")}'
    }
    
    # Add statistics table
    fig.add_trace(
        go.Table(
            header=dict(values=list(stats.keys()),
                       fill_color='#1a1a2e',
                       font=dict(color='white', size=12, family="Arial")),
            cells=dict(values=[list(stats.values())],
                      fill_color='#16213e',
                      font=dict(color='#e94560', size=11, family="Arial"))
        ),
        row=2, col=2
    )
    
    # Add main price chart
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=prices,
            mode='lines',
            name='NVDA Price',
            line=dict(width=3, color='#76b900'),
            fill='tozeroy',
            fillcolor='rgba(118, 185, 0, 0.1)'
        ),
        row=1, col=1
    )
    
    # Add daily changes bar chart
    fig.add_trace(
        go.Bar(
            x=dates[1:],
            y=daily_changes,
            name='Daily Change',
            marker_color='rgba(118, 185, 0, 0.8)',
            text=[f'{x:+.2f}%' for x in daily_changes],
            textposition='outside'
        ),
        row=1, col=2
    )
    
    # Update layout
    fig.update_layout(
        title_text=f'🚀 NVIDIA (NVDA) Stock Dashboard - Past 30 Days · {datetime.now().strftime("%Y-%m-%d")}',
        height=700,
        margin=dict(l=50, r=50, t=50, b=50),
        template='plotly_dark',
        paper_bgcolor='#0f0f1a',
        plot_bgcolor='#1a1a2e',
        showlegend=False,
        hovermode='closest'
    )
    
    return fig

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('jarvis-dashboards/nvda-30days.html'))
    parser.add_argument('--show', action='store_true', help='Open the output in your browser')
    args = parser.parse_args()
    
    try:
        fig = create_nvda_dashboard()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        fig.write_html(str(args.output), include_plotlyjs=True, full_html=True,
                       config={'responsive': True, 'displaylogo': False}, auto_open=args.show)
        print(f'📊 NVIDIA Dashboard saved to {args.output.resolve()}')
        return 0
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        print(f'❌ Dashboard failed: {exc}', file=sys.stderr)
        return 1

if __name__ == '__main__':
    raise SystemExit(main())
