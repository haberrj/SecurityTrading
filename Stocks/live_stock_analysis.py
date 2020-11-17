#!/usr/bin/python3

# Author: Ron Haber
# Date 15.11.2020
# This script will get live stock data for analysis

import os, sys
import time
import json, csv
import yfinance as yf
from yahoo_fin import stock_info as si
# Will need to look further into this library for the purposes of getting relevant live data

def GetLiveStockPrice(symbol):
    ticker = symbol.lower()
    try:
        price = si.get_live_price(ticker)
    except:
        return ""
    return price

def GetDetailedQuote(symbol):
    ticker = symbol.lower()
    try:
        quote_details = si.get_quote_table(ticker)
    except:
        return ""
    return quote_details

def GetAnalystInfo(symbol):
    ticker = symbol.lower()
    try:
        analysis = si.get_analysts_info(ticker)
    except:
        return ""
    return analysis

def Get5YearGrowthRate(symbol):
    ticker = symbol.lower() # used for data request
    name = ticker.upper() # used for parsing relevant data
    analysis = GetAnalystInfo(ticker)
    if(analysis == ""):
        return ""
    try:
        growth = float(analysis["Growth Estimates"][name][4].split("%")[0])
    except KeyError:
        return 0.0
    return growth

def GetStatistics(symbol):
    ticker = symbol.lower()
    val = si.get_stats_valuation(symbol)
    return val

def GetAccountingSheet(symbol):
    ticker = symbol.lower()
    financials = si.get_financials(symbol)
    return financials

# name = "MMM"
# print(GetStatistics(name))
# print("")
# print(GetAccountingSheet(name))