#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Flask API for Cryptocurrency Analysis System
提供加密货币分析、KOL跟踪、风险评估等功能的REST API
"""

from flask import Flask, jsonify, request
from flask_cors import CORS
import sqlite3
from pathlib import Path
from functools import wraps
import hashlib
from datetime import datetime

app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": "*"}})  # 允许跨域请求

# 数据库路径
DB_PATH = Path(__file__).parent / 'crypto_data.db'


# ============================================================================
# 数据库连接辅助函数
# ============================================================================

def get_db_connection():
    """创建数据库连接"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # 返回字典格式
    return conn


def query_db(query, args=(), one=False):
    """执行查询并返回结果"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(query, args)
    rv = cursor.fetchall()
    conn.close()
    return (rv[0] if rv else None) if one else rv


def execute_db(query, args=()):
    """执行INSERT/UPDATE/DELETE操作"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(query, args)
    conn.commit()
    last_id = cursor.lastrowid
    conn.close()
    return last_id


# ============================================================================
# 用户认证相关
# ============================================================================

def hash_password(password):
    """密码哈希"""
    return hashlib.sha256(password.encode()).hexdigest()


@app.route('/api/register', methods=['POST'])
def register():
    """用户注册"""
    data = request.json
    username = data.get('username')
    password = data.get('password')
    
    if not username or not password:
        return jsonify({'error': '用户名和密码不能为空'}), 400
    
    # 检查用户是否已存在
    user = query_db('SELECT id FROM users WHERE username = ?', [username], one=True)
    if user:
        return jsonify({'error': '用户名已存在'}), 400
    
    # 创建用户
    hashed_pw = hash_password(password)
    user_id = execute_db(
        'INSERT INTO users (username, password) VALUES (?, ?)',
        [username, hashed_pw]
    )
    
    return jsonify({
        'message': '注册成功',
        'user_id': user_id,
        'username': username
    }), 201


@app.route('/api/login', methods=['POST'])
def login():
    """用户登录"""
    data = request.json
    username = data.get('username')
    password = data.get('password')
    
    if not username or not password:
        return jsonify({'error': '用户名和密码不能为空'}), 400
    
    # 验证用户
    user = query_db(
        'SELECT id, username FROM users WHERE username = ? AND password = ?',
        [username, hash_password(password)],
        one=True
    )
    
    if not user:
        return jsonify({'error': '用户名或密码错误'}), 401
    
    return jsonify({
        'message': '登录成功',
        'user_id': user['id'],
        'username': user['username']
    })


# ============================================================================
# 查询1: 最波动查询 - 查询24h价格变化绝对值最大的币 并降序 并且去掉展示 NULL 值 
# ============================================================================

@app.route('/api/crypto/price-crash', methods=['GET'])
def price_crash():
    """
    查询24小时内价格波动最大的加密货币
    按价格变化绝对值降序排列（波动最大在前），去除NULL值
    """
    limit = request.args.get('limit', 50, type=int)
    
    rows = query_db(f'''
        SELECT symbol, name, price, market_cap,
               change_24h,
               ABS(change_24h) as abs_change_24h,
               volume, rank
        FROM crypto_prices 
        WHERE change_24h IS NOT NULL
        ORDER BY ABS(change_24h) DESC
        LIMIT {limit}
    ''')
    
    result = [dict(row) for row in rows]
    
    return jsonify({
        'count': len(result),
        'description': '24小时内价格波动最大的加密货币（按波动幅度降序排序）',
        'most_volatile_coins': result
    })


@app.route('/api/stats/avg-24h-change', methods=['GET'])
def avg_24h_change():
    """
    获取所有加密货币的平均24小时价格变化
    
    SQL: SELECT AVG(change_24h) AS avg_24h_change FROM crypto_prices WHERE change_24h IS NOT NULL
    """
    result = query_db(
        'SELECT AVG(change_24h) AS avg_24h_change FROM crypto_prices WHERE change_24h IS NOT NULL',
        one=True
    )
    
    return jsonify({
        'avg_24h_change': round(result['avg_24h_change'], 4) if result['avg_24h_change'] else 0,
        'description': '所有加密货币的平均24小时价格变化百分比'
    })


# ============================================================================
# 查询2: 市场对比查询 查询crypto_prices中最高的cap 超过了那些company cap 忽略null
# ============================================================================

@app.route('/api/comparison/crypto-vs-companies', methods=['GET'])
def crypto_vs_companies():
    """
    对比加密货币市值与传统公司市值
    找出市值超过公司的加密货币，并返回市值最高的加密货币信息
    """
    limit = request.args.get('limit', 50, type=int)
    
    # 获取最高市值的加密货币详细信息
    top_crypto = query_db(
        '''SELECT symbol, name, market_cap, price, change_24h, volume, rank
           FROM crypto_prices 
           WHERE market_cap IS NOT NULL
           ORDER BY market_cap DESC
           LIMIT 1''',
        one=True
    )
    
    if not top_crypto or not top_crypto['market_cap']:
        return jsonify({'error': '没有找到加密货币市值数据'}), 404
    
    max_crypto_cap = top_crypto['market_cap']
    
    # 找出市值被加密货币超过的公司
    rows = query_db(f'''
        SELECT c.rank, c.name, c.market_cap, c.price, c.country,
               (SELECT COUNT(*) FROM crypto_prices cp 
                WHERE cp.market_cap IS NOT NULL 
                AND cp.market_cap > c.market_cap) AS cryptos_higher_count
        FROM companies c
        WHERE c.market_cap IS NOT NULL
        AND c.market_cap > 0
        AND c.market_cap < ?
        ORDER BY c.market_cap DESC
        LIMIT {limit}
    ''', [max_crypto_cap])
    
    result = [dict(row) for row in rows]
    
    return jsonify({
        'max_crypto_market_cap': max_crypto_cap,
        'top_crypto': dict(top_crypto),
        'count': len(result),
        'description': '市值被加密货币超过的传统公司',
        'companies_exceeded': result
    })


# ============================================================================
# 查询3: 倒霉kol 查询那个kol拥有风险最高的币 忽略null
# ============================================================================

@app.route('/api/kol/unlucky-kol', methods=['GET'])
def unlucky_kol():
    """
    查询拥有风险最高币的KOL（倒霉的KOL）
    统计每个KOL持有的高风险币数量和风险总分
    
    风险计算逻辑：
    - 如果两个都是 NULL，忽略该记录（不显示）
    - 如果其中一个不是 NULL，使用不是 NULL 的那个值
    - 如果两个都不是 NULL，使用两者之和
    
    直接使用 kol_holdings 表自己的风险字段，不需要JOIN
    """
    rows = query_db('''
        SELECT kol_name,
               COUNT(DISTINCT token_address) AS risky_token_count,
               SUM(
                   CASE 
                       WHEN goplus_issues IS NOT NULL AND audit_issues IS NOT NULL 
                           THEN goplus_issues + audit_issues
                       WHEN goplus_issues IS NOT NULL 
                           THEN goplus_issues
                       WHEN audit_issues IS NOT NULL 
                           THEN audit_issues
                       ELSE 0
                   END
               ) AS total_risk_score,
               AVG(
                   CASE 
                       WHEN goplus_issues IS NOT NULL THEN goplus_issues
                       ELSE 0
                   END
               ) AS avg_goplus_issues,
               AVG(
                   CASE 
                       WHEN audit_issues IS NOT NULL THEN audit_issues
                       ELSE 0
                   END
               ) AS avg_audit_issues,
               SUM(holding_amount) AS total_holding_amount,
               COUNT(*) AS position_count,
               GROUP_CONCAT(DISTINCT symbol) AS held_symbols
        FROM kol_holdings
        WHERE (goplus_issues IS NOT NULL OR audit_issues IS NOT NULL)
        AND (goplus_issues > 0 OR audit_issues > 0)
        AND holding_amount IS NOT NULL
        GROUP BY kol_name
        HAVING total_risk_score > 0
        ORDER BY total_risk_score DESC, risky_token_count DESC
    ''')
    
    result = [dict(row) for row in rows]
    
    return jsonify({
        'count': len(result),
        'description': '拥有风险最高币的倒霉KOL（使用kol_holdings表的风险数据）',
        'unlucky_kols': result
    })

# ============================================================================
# 查询4: 查询每个kol到资金总投入量
# ============================================================================


@app.route('/api/kol/total-holdings', methods=['GET'])
def kol_total_holdings():
    """
    获取每个KOL的总投入金额（价格 × 持有量之和）
    
    计算方法：SUM(price * holding_amount)
    - 直接相乘，不做单位转换（因为 holding_amount 单位不统一）
    - 过滤异常数据：price < $10,000, holding_amount < 1e15, 结果 < $1B
    - 忽略 price 或 holding_amount 为 NULL 的记录
    
    参数：
    - min: 最小投入金额（默认为0，单位：美元）
    
    SQL: SELECT kol_name, 
                SUM(CAST(REPLACE(REPLACE(price, '$', ''), ',', '') AS REAL) * holding_amount) AS total_investment
         FROM kol_holdings 
         WHERE price IS NOT NULL 
           AND price != '' 
           AND holding_amount IS NOT NULL
         GROUP BY kol_name
    """
    min_investment = request.args.get('min', 0, type=float)
    
    rows = query_db('''
        SELECT kol_name, 
               COUNT(*) AS token_count,
               SUM(CAST(REPLACE(REPLACE(price, '$', ''), ',', '') AS REAL) * holding_amount) AS total_investment,
               AVG(CAST(REPLACE(REPLACE(price, '$', ''), ',', '') AS REAL) * holding_amount) AS avg_investment,
               MAX(CAST(REPLACE(REPLACE(price, '$', ''), ',', '') AS REAL) * holding_amount) AS max_investment
        FROM kol_holdings 
        WHERE price IS NOT NULL 
          AND price != '' 
          AND holding_amount IS NOT NULL
          AND CAST(REPLACE(REPLACE(price, '$', ''), ',', '') AS REAL) > 0
          AND CAST(REPLACE(REPLACE(price, '$', ''), ',', '') AS REAL) < 10000
          AND holding_amount < 1e15
          AND (CAST(REPLACE(REPLACE(price, '$', ''), ',', '') AS REAL) * holding_amount) < 1e9
        GROUP BY kol_name 
        HAVING total_investment > ?
        ORDER BY total_investment DESC
    ''', [min_investment])
    
    def format_value(val):
        """将数字格式化为可读的美元金额"""
        if val is None:
            return None
        if val >= 1e9:
            return f'${val/1e9:.2f}B'
        elif val >= 1e6:
            return f'${val/1e6:.2f}M'
        elif val >= 1e3:
            return f'${val/1e3:.2f}K'
        elif val >= 1:
            return f'${val:.2f}'
        elif val >= 0.01:
            return f'${val:.4f}'
        elif val >= 0.0001:
            return f'${val:.6f}'
        elif val >= 1e-10:
            # 对于非常小的数值，使用科学计数法
            return f'${val:.2e}'
        else:
            return '< $1e-10'
    
    result = []
    for row in rows:
        row_dict = dict(row)
        # 将原始数值也格式化为普通数字（非科学计数法）
        if row_dict['total_investment'] is not None:
            if row_dict['total_investment'] >= 0.0001:
                row_dict['total_investment'] = round(row_dict['total_investment'], 6)
            else:
                row_dict['total_investment'] = float(f"{row_dict['total_investment']:.10f}")
        
        if row_dict['avg_investment'] is not None:
            if row_dict['avg_investment'] >= 0.0001:
                row_dict['avg_investment'] = round(row_dict['avg_investment'], 6)
            else:
                row_dict['avg_investment'] = float(f"{row_dict['avg_investment']:.10f}")
        
        if row_dict['max_investment'] is not None:
            if row_dict['max_investment'] >= 0.0001:
                row_dict['max_investment'] = round(row_dict['max_investment'], 6)
            else:
                row_dict['max_investment'] = float(f"{row_dict['max_investment']:.10f}")
        
        # 添加格式化的字段
        row_dict['total_investment_formatted'] = format_value(row_dict['total_investment'])
        row_dict['avg_investment_formatted'] = format_value(row_dict['avg_investment'])
        row_dict['max_investment_formatted'] = format_value(row_dict['max_investment'])
        result.append(row_dict)
    
    return jsonify({
        'count': len(result),
        'note': '计算方式：price × holding_amount（未做单位转换）。已过滤异常数据：price < $10,000, holding_amount < 1e15, 单币投入 < $1B',
        'kols': result
    })


# ============================================================================
# 查询5: 幸运kol: 查看那个kol拥有24h内暴涨最大的币 忽略null
# ============================================================================

@app.route('/api/kol/lucky-kol', methods=['GET'])
def lucky_kol():
    """
    查询拥有24小时内暴涨最大币的KOL（幸运的KOL）
    统计每个KOL持有的暴涨币数量和平均涨幅
    """
    min_change = request.args.get('min_change', 10, type=float)  # 默认至少涨10%
    
    rows = query_db('''
        SELECT k.kol_name,
               k.symbol,
               k.token_address,
               k.holding_amount,
               c.price,
               c.change_24h,
               c.market_cap,
               c.volume
        FROM kol_holdings k
        JOIN crypto_prices c ON k.symbol = c.symbol
        WHERE c.change_24h IS NOT NULL
        AND c.change_24h > ?
        AND k.holding_amount IS NOT NULL
        ORDER BY c.change_24h DESC
    ''', [min_change])
    
    # 统计每个KOL的暴涨币
    kol_stats = query_db('''
        SELECT k.kol_name,
               COUNT(DISTINCT k.symbol) AS moon_coin_count,
               AVG(c.change_24h) AS avg_gain_24h,
               MAX(c.change_24h) AS max_gain_24h,
               SUM(k.holding_amount) AS total_holding_amount
        FROM kol_holdings k
        JOIN crypto_prices c ON k.symbol = c.symbol
        WHERE c.change_24h IS NOT NULL
        AND c.change_24h > ?
        AND k.holding_amount IS NOT NULL
        GROUP BY k.kol_name
        ORDER BY avg_gain_24h DESC
    ''', [min_change])
    
    result_holdings = [dict(row) for row in rows]
    result_stats = [dict(row) for row in kol_stats]
    
    return jsonify({
        'count': len(result_holdings),
        'min_change_threshold': min_change,
        'description': '拥有24小时内暴涨币的幸运KOL',
        'lucky_kol_stats': result_stats,
        'lucky_holdings': result_holdings
    })


# ============================================================================
# 查询6: 极度推广：查看新发货币中那个货币的做市商最多 忽略null
# ============================================================================

@app.route('/api/newcoins/top-makers', methods=['GET'])
def top_makers_newcoins():
    """
    查询做市商最多的新发货币
    从 token_risks 表统计每个代币的做市商数量
    
    风险计算逻辑：使用不是NULL的值
    按 token_address 分组（因为每个币地址唯一）
    """
    limit = request.args.get('limit', 20, type=int)
    
    rows = query_db(f'''
        SELECT token_symbol, token_name, token_address,
               SUM(makers) AS total_makers,
               SUM(volume) AS total_volume,
               SUM(liquidity) AS total_liquidity,
               AVG(
                   CASE 
                       WHEN goplus_issues IS NOT NULL AND audit_issues IS NOT NULL 
                           THEN goplus_issues + audit_issues
                       WHEN goplus_issues IS NOT NULL 
                           THEN goplus_issues
                       WHEN audit_issues IS NOT NULL 
                           THEN audit_issues
                       ELSE 0
                   END
               ) AS avg_risk_score,
               MIN(pair_age) AS earliest_pair_age
        FROM token_risks
        WHERE makers IS NOT NULL
        AND makers > 0
        GROUP BY token_address
        HAVING total_makers > 0
        ORDER BY total_makers DESC
        LIMIT {limit}
    ''')
    
    result = [dict(row) for row in rows]
    
    return jsonify({
        'count': len(result),
        'description': '做市商最多的新发货币（极度推广，正确的风险计算）',
        'top_makers_coins': result
    })

# ============================================================================
# 查询7: 刚刚出生：根据age 来进行升序 排序新币 忽略null
# ============================================================================

@app.route('/api/newcoins/newest', methods=['GET'])
def newest_coins():
    """
    查询最新出生的币（根据 pair_age 升序排序）
    pair_age 已转换为秒数，值越小越新
    """
    limit = request.args.get('limit', 50, type=int)
    max_age_hours = request.args.get('max_age_hours', 24, type=int)  # 默认24小时内
    max_age_seconds = max_age_hours * 3600
    
    rows = query_db(f'''
        SELECT token_symbol, token_name, token_address, network,
               pair_age,
               CAST(pair_age / 60.0 AS INTEGER) AS age_minutes,
               CAST(pair_age / 3600.0 AS REAL) AS age_hours,
               price, volume, liquidity, market_cap,
               makers, buys, sells,
               goplus_issues, audit_issues,
               change_1h, change_6h, change_24h
        FROM token_risks
        WHERE pair_age IS NOT NULL
        AND pair_age > 0
        AND pair_age <= ?
        ORDER BY pair_age ASC
        LIMIT {limit}
    ''', [max_age_seconds])
    
    result = [dict(row) for row in rows]
    
    return jsonify({
        'count': len(result),
        'max_age_hours': max_age_hours,
        'description': f'最新出生的币（{max_age_hours}小时内）',
        'newest_coins': result
    })


# ============================================================================
# 查询8: 撤池警告：查询市值很低的币（按 market_cap 升序排序）忽略null
# ============================================================================

@app.route('/api/warnings/low-cap', methods=['GET'])
def low_cap_warning():
    """
    撤池警告：查询市值很低的新币（没钱的池子）
    从 token_risks 表查询低市值币（按 market_cap 升序排序）
    """
    limit = request.args.get('limit', 50, type=int)
    max_cap = request.args.get('max_cap', 100000, type=float)  # 默认10万以下
    
    # 从新币查询低市值
    rows = query_db(f'''
        SELECT token_symbol, token_name, token_address, network,
               market_cap, liquidity, price, volume,
               CASE 
                   WHEN goplus_issues IS NOT NULL AND audit_issues IS NOT NULL 
                       THEN goplus_issues + audit_issues
                   WHEN goplus_issues IS NOT NULL 
                       THEN goplus_issues
                   WHEN audit_issues IS NOT NULL 
                       THEN audit_issues
                   ELSE 0
               END AS risk_score,
               pair_age, makers
        FROM token_risks
        WHERE market_cap IS NOT NULL
        AND market_cap > 0
        AND market_cap < ?
        ORDER BY market_cap ASC
        LIMIT {limit}
    ''', [max_cap])
    
    result = [dict(row) for row in rows]
    
    return jsonify({
        'count': len(result),
        'max_cap': max_cap,
        'description': '撤池警告：市值极低的新币（没钱的池子，可能面临撤池风险）',
        'low_cap_coins': result
    })

# ============================================================================
# 查询9: 最受欢迎网络：统计新发币中每个网络的次数 忽略null
# ============================================================================

@app.route('/api/networks/popular', methods=['GET'])
def popular_networks():
    """
    统计新发币中最受欢迎的网络
    从 token_risks 和 kol_holdings 表统计每个网络的代币数量
    """
    # 从新币表统计
    newcoin_networks = query_db('''
        SELECT network,
               COUNT(*) AS coin_count,
               COUNT(DISTINCT token_symbol) AS unique_tokens,
               SUM(volume) AS volume,
               AVG(liquidity) AS avg_liquidity,
               AVG(makers) AS avg_makers,
               SUM(
                   CASE 
                       WHEN (goplus_issues IS NOT NULL OR audit_issues IS NOT NULL)
                       AND (goplus_issues > 0 OR audit_issues > 0)
                       THEN 1 
                       ELSE 0 
                   END
               ) AS risky_count
        FROM token_risks
        WHERE network IS NOT NULL
        AND network != ''
        AND network != ' '
        GROUP BY network
        ORDER BY coin_count DESC
    ''')
    
    # 从KOL持仓表统计
    kol_networks = query_db('''
        SELECT network,
               COUNT(*) AS holding_count,
               COUNT(DISTINCT kol_name) AS kol_count,
               COUNT(DISTINCT symbol) AS unique_tokens,
               SUM(holding_amount) AS total_holdings
        FROM kol_holdings
        WHERE network IS NOT NULL
        AND network != ''
        AND network != ' '
        GROUP BY network
        ORDER BY holding_count DESC
    ''')
    
    result_newcoins = [dict(row) for row in newcoin_networks]
    result_kol = [dict(row) for row in kol_networks]
    
    # 对结果按币数量降序排序
    result_newcoins.sort(key=lambda x: x.get('coin_count', 0), reverse=True)
    result_kol.sort(key=lambda x: x.get('holding_count', 0), reverse=True)
    
    return jsonify({
        'count_newcoin_networks': len(result_newcoins),
        'count_kol_networks': len(result_kol),
        'description': '最受欢迎的网络（新币和KOL持仓统计）',
        'newcoin_networks': result_newcoins,
        'kol_networks': result_kol
    })

# ============================================================================
# 查询10: 太贵了：联合3个表查询那些crypto_prices 价格很高 忽略null
# ============================================================================

@app.route('/api/crypto/expensive', methods=['GET'])
def expensive_crypto():
    """
    获取价格最高的加密货币，并与KOL持仓、新币进行对比
    
    联合查询：crypto_prices, kol_holdings, token_risks
    找出价格最高的加密货币，忽略NULL值
    """
    limit = request.args.get('limit', 20, type=int)
    
    # 获取价格最高的加密货币
    rows = query_db(f'''
        SELECT c.symbol, c.name, c.price, c.market_cap,
               c.rank, c.change_24h,
               c.volume,
               (SELECT COUNT(*) FROM kol_holdings k 
                WHERE k.symbol = c.symbol AND k.holding_amount IS NOT NULL) AS kol_holders,
               (SELECT COUNT(*) FROM token_risks r 
                WHERE r.token_symbol = c.symbol) AS risk_records
        FROM crypto_prices c
        WHERE c.price IS NOT NULL
        AND c.price > 0
        ORDER BY c.price DESC
        LIMIT {limit}
    ''')
    
    # 获取平均价格用于对比
    avg_price = query_db(
        'SELECT AVG(price) AS avg FROM crypto_prices WHERE price IS NOT NULL AND price > 0',
        one=True
    )
    
    result = [dict(row) for row in rows]
    
    return jsonify({
        'count': len(result),
        'avg_price': avg_price['avg'],
        'description': '价格最高的加密货币（联合查询3个表）',
        'expensive_cryptos': result
    })


# ============================================================================
# 查询11: 不如买我：查询company中股价价格最贵的股票超过了3个表中的那些虚拟货币 忽略null
# ============================================================================

@app.route('/api/comparison/stocks-vs-crypto', methods=['GET'])
def stocks_vs_crypto():
    """
    对比传统公司股价与加密货币价格
    
    查询公司中价格最高的股票，并找出价格低于这些股票的加密货币
    联合查询：companies, crypto_prices, kol_holdings, token_risks
    """
    limit = request.args.get('limit', 10, type=int)
    
    # 获取价格最高的传统公司股票
    top_stocks = query_db(f'''
        SELECT name, price AS stock_price, market_cap, country, rank
        FROM companies
        WHERE price IS NOT NULL
        AND price > 0
        ORDER BY price DESC
        LIMIT {limit}
    ''')
    
    if not top_stocks:
        return jsonify({'error': '没有找到公司股价数据'}), 404
    
    # 获取最高股价
    max_stock_price = top_stocks[0]['stock_price']
    
    # 查询价格低于最高股价的加密货币（从3个表联合查询）
    cheaper_cryptos = query_db('''
        SELECT c.symbol, c.name, c.price, c.market_cap,
               c.change_24h,
               (SELECT COUNT(*) FROM kol_holdings k 
                WHERE k.symbol = c.symbol AND k.holding_amount IS NOT NULL) AS kol_holders,
               (SELECT AVG(k.holding_amount) FROM kol_holdings k 
                WHERE k.symbol = c.symbol AND k.holding_amount IS NOT NULL) AS avg_kol_holding,
               (SELECT COUNT(*) FROM token_risks r 
                WHERE r.token_symbol = c.symbol) AS risk_records,
               (SELECT AVG(r.goplus_issues) FROM token_risks r 
                WHERE r.token_symbol = c.symbol AND r.goplus_issues IS NOT NULL) AS avg_risk_score
        FROM crypto_prices c
        WHERE c.price IS NOT NULL
        AND c.price > 0
        AND c.price < ?
        ORDER BY c.price DESC
        LIMIT 100
    ''', [max_stock_price])
    
    # 统计比较
    total_cryptos_cheaper = query_db(
        'SELECT COUNT(*) AS count FROM crypto_prices WHERE price IS NOT NULL AND price > 0 AND price < ?',
        [max_stock_price],
        one=True
    )
    
    result_stocks = [dict(row) for row in top_stocks]
    result_cryptos = [dict(row) for row in cheaper_cryptos]
    
    return jsonify({
        'max_stock_price': max_stock_price,
        'total_cryptos_cheaper_than_max_stock': total_cryptos_cheaper['count'],
        'description': '传统股票 vs 加密货币价格对比（联合3个表查询）',
        'top_expensive_stocks': result_stocks,
        'cheaper_cryptos_sample': result_cryptos[:20]  # 只返回前20个样本
    })


# ============================================================================
# 查询12: 出大问题：查询那个新币的问题最多
# 风险计算：如果两个都是null则忽略，如果其中一个不是null则选取不是null的那个
# ============================================================================

@app.route('/api/newcoins/most-problematic', methods=['GET'])
def most_problematic_newcoins():
    """
    查询问题最多的新币
    
    风险计算逻辑：
    - 如果 goplus_issues 和 audit_issues 都是 NULL，忽略该记录
    - 如果其中一个不是 NULL，使用不是 NULL 的那个值作为风险分数
    - 如果两个都不是 NULL，使用两者之和
    """
    limit = request.args.get('limit', 50, type=int)
    
    rows = query_db(f'''
        SELECT token_symbol, token_name, token_address, network,
               goplus_issues, audit_issues,
               CASE 
                   WHEN goplus_issues IS NOT NULL AND audit_issues IS NOT NULL 
                       THEN goplus_issues + audit_issues
                   WHEN goplus_issues IS NOT NULL 
                       THEN goplus_issues
                   WHEN audit_issues IS NOT NULL 
                       THEN audit_issues
                   ELSE 0
               END AS total_risk_score,
               price, volume, liquidity, market_cap,
               pair_age, makers, buys, sells,
               change_1h, change_6h, change_24h
        FROM token_risks
        WHERE (goplus_issues IS NOT NULL OR audit_issues IS NOT NULL)
        AND (goplus_issues > 0 OR audit_issues > 0)
        ORDER BY total_risk_score DESC, volume DESC
        LIMIT {limit}
    ''')
    
    # 统计风险币数量
    risk_stats = query_db('''
        SELECT 
            COUNT(*) AS total_risky_coins,
            SUM(CASE WHEN goplus_issues IS NOT NULL AND audit_issues IS NOT NULL THEN 1 ELSE 0 END) AS both_issues,
            SUM(CASE WHEN goplus_issues IS NOT NULL AND audit_issues IS NULL THEN 1 ELSE 0 END) AS only_goplus,
            SUM(CASE WHEN goplus_issues IS NULL AND audit_issues IS NOT NULL THEN 1 ELSE 0 END) AS only_audit
        FROM token_risks
        WHERE (goplus_issues IS NOT NULL OR audit_issues IS NOT NULL)
        AND (goplus_issues > 0 OR audit_issues > 0)
    ''', one=True)
    
    result = [dict(row) for row in rows]
    
    return jsonify({
        'count': len(result),
        'statistics': dict(risk_stats),
        'description': '问题最多的新币（正确的风险计算逻辑）',
        'most_problematic_coins': result
    })


# ============================================================================
# 查询13: 有趣的Token：查询包含特定关键词的新币
# ============================================================================

@app.route('/api/newcoins/interesting-tokens', methods=['GET'])
def interesting_tokens():
    """
    查询有趣的Token：包含特定关键词的新币
    
    默认关键词：屎
    可通过 keywords 参数自定义搜索关键词（逗号分隔）
    """
    # 获取自定义关键词或使用默认值
    keywords_param = request.args.get('keywords', '币安人生,屎,😂')
    keywords = [k.strip() for k in keywords_param.split(',') if k.strip()]
    
    limit = request.args.get('limit', 100, type=int)
    
    # 构建 LIKE 查询条件
    like_conditions = ' OR '.join(['token_name LIKE ?' for _ in keywords])
    like_args = [f'%{keyword}%' for keyword in keywords]
    
    rows = query_db(f'''
        SELECT token_symbol, token_name, token_address, network,
               price, volume, liquidity, market_cap,
               goplus_issues, audit_issues,
               CASE 
                   WHEN goplus_issues IS NOT NULL AND audit_issues IS NOT NULL 
                       THEN goplus_issues + audit_issues
                   WHEN goplus_issues IS NOT NULL 
                       THEN goplus_issues
                   WHEN audit_issues IS NOT NULL 
                       THEN audit_issues
                   ELSE 0
               END AS risk_score,
               pair_age, makers, buys, sells,
               change_1h, change_6h, change_24h
        FROM token_risks
        WHERE ({like_conditions})
        AND token_name IS NOT NULL
        ORDER BY volume DESC, market_cap DESC
        LIMIT {limit}
    ''', like_args)
    
    result = [dict(row) for row in rows]
    
    # 按关键词分组统计
    keyword_stats = {}
    for keyword in keywords:
        count = sum(1 for r in result if keyword in r['token_name'])
        keyword_stats[keyword] = count
    
    return jsonify({
        'count': len(result),
        'keywords': keywords,
        'keyword_statistics': keyword_stats,
        'description': f'包含特定关键词的有趣Token：{", ".join(keywords)}',
        'interesting_tokens': result
    })


# ============================================================================
# 通用搜索：搜索所有表中的币（按名称或Symbol）
# ============================================================================

@app.route('/api/search/coins', methods=['GET'])
def search_coins():
    """
    通用币搜索：在所有表中搜索币的名称或Symbol
    
    搜索范围：crypto_prices, kol_holdings, token_risks
    支持模糊搜索
    """
    keyword = request.args.get('keyword', '').strip()
    limit = request.args.get('limit', 50, type=int)
    
    if not keyword:
        return jsonify({'error': '请输入搜索关键词'}), 400
    
    search_pattern = f'%{keyword}%'
    results = {
        'keyword': keyword,
        'crypto_prices': [],
        'kol_holdings': [],
        'token_risks': [],
        'total_count': 0
    }
    
    # 搜索 crypto_prices 表
    crypto_rows = query_db('''
        SELECT symbol, name, price, market_cap, rank,
               change_24h, volume,
               'crypto_prices' as source
        FROM crypto_prices
        WHERE (symbol LIKE ? OR name LIKE ?)
        AND symbol IS NOT NULL
        ORDER BY market_cap DESC
        LIMIT ?
    ''', [search_pattern, search_pattern, limit])
    results['crypto_prices'] = [dict(row) for row in crypto_rows]
    
    # 搜索 kol_holdings 表
    kol_rows = query_db('''
        SELECT DISTINCT symbol, token_address, network,
               price, holding_amount, kol_name,
               goplus_issues, audit_issues,
               'kol_holdings' as source
        FROM kol_holdings
        WHERE (symbol LIKE ? OR token_address LIKE ?)
        AND symbol IS NOT NULL
        ORDER BY holding_amount DESC
        LIMIT ?
    ''', [search_pattern, search_pattern, limit])
    results['kol_holdings'] = [dict(row) for row in kol_rows]
    
    # 搜索 token_risks 表
    token_rows = query_db('''
        SELECT token_symbol, token_name, token_address, network,
               price, volume, liquidity, market_cap,
               goplus_issues, audit_issues,
               CASE 
                   WHEN goplus_issues IS NOT NULL AND audit_issues IS NOT NULL 
                       THEN goplus_issues + audit_issues
                   WHEN goplus_issues IS NOT NULL 
                       THEN goplus_issues
                   WHEN audit_issues IS NOT NULL 
                       THEN audit_issues
                   ELSE 0
               END AS risk_score,
               pair_age, makers,
               'token_risks' as source
        FROM token_risks
        WHERE (token_symbol LIKE ? OR token_name LIKE ? OR token_address LIKE ?)
        AND token_symbol IS NOT NULL
        ORDER BY volume DESC
        LIMIT ?
    ''', [search_pattern, search_pattern, search_pattern, limit])
    results['token_risks'] = [dict(row) for row in token_rows]
    
    results['total_count'] = len(results['crypto_prices']) + len(results['kol_holdings']) + len(results['token_risks'])
    
    return jsonify(results)


# ============================================================================
# 用户收藏功能
# ============================================================================

@app.route('/api/favorites', methods=['POST'])
def add_favorite():
    """添加收藏的代币"""
    data = request.json
    user_id = data.get('user_id')
    token_name = data.get('token_name')
    token_symbol = data.get('token_symbol')
    token_address = data.get('token_address')
    network = data.get('network')
    
    if not all([user_id, token_symbol]):
        return jsonify({'error': '缺少必要参数'}), 400
    
    # 检查是否已收藏
    exists = query_db(
        'SELECT id FROM user_favorites WHERE user_id = ? AND token_address = ?',
        [user_id, token_address],
        one=True
    )
    
    if exists:
        return jsonify({'error': '已经收藏过该代币'}), 400
    
    favorite_id = execute_db(
        '''INSERT INTO user_favorites 
           (user_id, token_name, token_symbol, token_address, network) 
           VALUES (?, ?, ?, ?, ?)''',
        [user_id, token_name, token_symbol, token_address, network]
    )
    
    return jsonify({
        'message': '收藏成功',
        'favorite_id': favorite_id
    }), 201


@app.route('/api/favorites/<int:user_id>', methods=['GET'])
def get_favorites(user_id):
    """获取用户的收藏列表"""
    rows = query_db(
        '''SELECT id, token_name, token_symbol, token_address, network, added_at 
           FROM user_favorites 
           WHERE user_id = ? 
           ORDER BY added_at DESC''',
        [user_id]
    )
    
    result = [dict(row) for row in rows]
    
    return jsonify({
        'user_id': user_id,
        'count': len(result),
        'favorites': result
    })


@app.route('/api/favorites/<int:favorite_id>', methods=['DELETE'])
def delete_favorite(favorite_id):
    """删除收藏"""
    execute_db('DELETE FROM user_favorites WHERE id = ?', [favorite_id])
    
    return jsonify({
        'message': '删除成功',
        'favorite_id': favorite_id
    })


# ============================================================================
# 基础查询接口
# ============================================================================

@app.route('/api/crypto', methods=['GET'])
def get_crypto_prices():
    """获取加密货币价格列表"""
    limit = request.args.get('limit', 50, type=int)
    offset = request.args.get('offset', 0, type=int)
    sort_by = request.args.get('sort', 'rank')
    
    rows = query_db(f'''
        SELECT symbol, name, price, market_cap, rank,
               change_24h, volume
        FROM crypto_prices 
        ORDER BY {sort_by} ASC
        LIMIT {limit} OFFSET {offset}
    ''')
    
    result = [dict(row) for row in rows]
    
    return jsonify({
        'count': len(result),
        'coins': result
    })


@app.route('/api/crypto/<symbol>', methods=['GET'])
def get_crypto_detail(symbol):
    """获取特定加密货币的详细信息"""
    crypto = query_db(
        'SELECT * FROM crypto_prices WHERE symbol = ?',
        [symbol.upper()],
        one=True
    )
    
    if not crypto:
        return jsonify({'error': '未找到该代币'}), 404
    
    return jsonify(dict(crypto))


@app.route('/api/kol', methods=['GET'])
def get_kol_holdings():
    """获取KOL持仓列表"""
    kol_name = request.args.get('kol')
    network = request.args.get('network')
    
    query = 'SELECT * FROM kol_holdings WHERE 1=1'
    args = []
    
    if kol_name:
        query += ' AND kol_name LIKE ?'
        args.append(f'%{kol_name}%')
    
    if network:
        query += ' AND network = ?'
        args.append(network)
    
    query += ' ORDER BY holding_amount DESC LIMIT 100'
    
    rows = query_db(query, args)
    result = [dict(row) for row in rows]
    
    return jsonify({
        'count': len(result),
        'holdings': result
    })


@app.route('/api/newcoins', methods=['GET'])
def get_newcoins():
    """获取新币列表（从 token_risks 表）"""
    min_issues = request.args.get('min_issues', 0, type=int)
    limit = request.args.get('limit', 100, type=int)
    
    rows = query_db(
        '''SELECT token_symbol, token_name, token_address, network,
                  price, volume, liquidity, market_cap,
                  goplus_issues, audit_issues, pair_age,
                  change_24h, change_1h
           FROM token_risks 
           WHERE goplus_issues >= ? OR audit_issues >= ?
           ORDER BY volume DESC 
           LIMIT ?''',
        [min_issues, min_issues, limit]
    )
    
    result = [dict(row) for row in rows]
    
    return jsonify({
        'count': len(result),
        'description': '新币列表（包含风险评估和 pair_age）',
        'newcoins': result
    })


@app.route('/api/companies', methods=['GET'])
def get_companies():
    """获取传统公司市值对比数据"""
    limit = request.args.get('limit', 50, type=int)
    
    rows = query_db(f'''
        SELECT rank, name, market_cap, price, country 
        FROM companies 
        ORDER BY rank ASC 
        LIMIT {limit}
    ''')
    
    result = [dict(row) for row in rows]
    
    return jsonify({
        'count': len(result),
        'companies': result
    })


# ============================================================================
# 健康检查和文档
# ============================================================================

@app.route('/')
def index():
    """API文档"""
    return jsonify({
        'name': 'Cryptocurrency Analysis API',
        'version': '1.0.0',
        'description': '加密货币分析、KOL跟踪、风险评估API',
        'endpoints': {
            'authentication': {
                'POST /api/register': '用户注册',
                'POST /api/login': '用户登录'
            },
            'analytics': {
                'GET /api/crypto/price-crash': '24h价格暴跌查询（降序）',
                'GET /api/stats/avg-24h-change': '平均24h价格变化（主流币）',
                'GET /api/comparison/crypto-vs-companies': '加密货币市值vs公司市值对比',
                'GET /api/crypto/above-avg-marketcap': '市场帽高于平均的币（主流币）',
                'GET /api/kol/unlucky-kol': '倒霉KOL（持有风险最高的币）✅',
                'GET /api/kol/total-holdings': '每个KOL的总投入量（价格×持有量）',
                'GET /api/kol/lucky-kol': '幸运KOL（持有24h暴涨币）',
                'GET /api/kol/high-risk-holdings': 'KOL持有的高风险新币✅',
                'GET /api/newcoins/top-makers': '做市商最多的新币✅',
                'GET /api/crypto/safe-recommendations': '安全币推荐（主流币）',
                'GET /api/newcoins/newest': '最新出生的币（按age升序）',
                'GET /api/newcoins/top-volume': '高交易量新币✅',
                'GET /api/warnings/low-liquidity': '撤池警告（低市值币）✅',
                'GET /api/crypto/negative-trends': '负面变化趋势新币✅',
                'GET /api/networks/popular': '最受欢迎网络统计✅',
                'GET /api/kol/risky-positions': 'KOL的高风险持仓✅',
                'GET /api/crypto/expensive': '价格最高的加密货币（联合3表）',
                'GET /api/comparison/stocks-vs-crypto': '股票vs加密货币价格对比（联合3表）',
                'GET /api/newcoins/most-problematic': '⭐️ 问题最多的新币（正确风险计算）',
                'GET /api/newcoins/interesting-tokens': '🎯 有趣的Token（包含特定关键词：屎、🇨🇳、🇺🇸）'
            },
            'data': {
                'GET /api/crypto': '加密货币列表（主流币）',
                'GET /api/crypto/<symbol>': '加密货币详情（主流币）',
                'GET /api/kol': 'KOL持仓列表',
                'GET /api/newcoins': '新币列表（含风险评估和pair_age）',
                'GET /api/companies': '传统公司市值'
            },
            'favorites': {
                'POST /api/favorites': '添加收藏',
                'GET /api/favorites/<user_id>': '获取用户收藏',
                'DELETE /api/favorites/<id>': '删除收藏'
            }
        }
    })


@app.route('/health')
def health():
    """健康检查"""
    return jsonify({'status': 'ok', 'database': str(DB_PATH.exists())})


# ============================================================================
# 启动应用
# ============================================================================

if __name__ == '__main__':
    print("="*60)
    print("🚀 Starting Cryptocurrency Analysis API")
    print("="*60)
    print(f"📂 Database: {DB_PATH}")
    print(f"🌐 Server: http://localhost:9999")
    print(f"📚 Documentation: http://localhost:9999")
    print("="*60)
    
    app.run(debug=True, host='0.0.0.0', port=9999)
