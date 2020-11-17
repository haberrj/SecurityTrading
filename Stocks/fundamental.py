#!/usr/bin/python3

# Author: Ron Haber
# Date: 17.11.2020
# This script will take the previously found data and conduct further analysis on it
# Each Risk valuation will have a weight and a multiplier

import os, sys
import json, csv

def ReadOutputCSV(output_file):
    with open(output_file, "r") as csv_file:
        data = [{k: v for k, v in row.items()}
                for row in csv.DictReader(csv_file, skipinitialspace=True)]
    return data

def GetStockInfoJson(direc, symbol):
    info_json = direc + "Stock_Data/" + symbol + "/" + symbol + "_info.json"
    with open(info_json, "r") as stock_json:
        data = json.load(stock_json)
    return data

def GetIntrinsicValueStocks(stock_data):
    intrinsic_value = []
    for stock in stock_data:
        if(stock["intrinsic_worth"] == "1"):
            intrinsic_value.append(stock)
    return intrinsic_value

def GetHighYieldDividendStocks(stock_data):
    high_yield = 3.00 # Can be changed later
    stocks = []
    for stock in stock_data:
        if(float(stock["dividend_rate"]) >= high_yield):
            stocks.append(stock)
    return stocks

def CheckMarketCap(stock):
    market_cap = stock["marketCap"]
    upper_threshold = 10000000000 # 10 bil
    lower_threshold = 2000000000 # 2 bil
    if(market_cap >= upper_threshold):
        size_factor = 0 # large
    elif(market_cap =< lower_threshold):
        size_factor = 2


home = "/home/ronhaber/Documents/Stock_Docs/"
output_file = home + "output_info.csv"
data = ReadOutputCSV(output_file)
intrinsic_value = GetIntrinsicValueStocks(data)
stocks = GetHighYieldDividendStocks(data)
print("Number of Intrinsic Stocks: ", len(intrinsic_value))
for stock in intrinsic_value:
    print(stock["name"])
print("Number of High Yield Dividends: ", len(stocks))
for stock in stocks:
    print(stock["name"])