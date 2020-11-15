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