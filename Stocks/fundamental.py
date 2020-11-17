#!/usr/bin/python3

# Author: Ron Haber
# Date: 17.11.2020
# This script will take the previously found data and conduct further analysis on it

import os, sys
import json, csv

def ReadOutputCSV(output_file):
    with open(output_file, "r") as csv_file:
        data = [{k: v for k, v in row.items()}
                for row in csv.DictReader(csv_file, skipinitialspace=True)]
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

output_file = "/home/ronhaber/Documents/Stock_Docs/output_info.csv"
data = ReadOutputCSV(output_file)
intrinsic_value = GetIntrinsicValueStocks(data)
stocks = GetHighYieldDividendStocks(data)