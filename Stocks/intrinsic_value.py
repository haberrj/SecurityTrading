#!/usr/bin/python3

# Author: Ron Haber
# Date 21.12.2020
# This script will calculate the intrinsic values of the companies that have been collected

import os, sys
import json, csv
import pandas as pd 
import yfinance as yf
import argparse
import stock_info as sinfo 

def CalculateIntrinsicValue(eps, gr, min_rr, safety_margin, pe_ratio, timeframe):
    # timeframe is time in years (to be changed later)
    if((2*gr) < pe_ratio):
        pe_ratio = 2*gr
    for i in range(1, timeframe):
        eps = eps * (1+(gr/100.00))
    value = eps * pe_ratio
    for i in range(1, timeframe):
        value = value/(1+min_rr)
    final_price = value * safety_margin
    return final_price

def GetRelevantIntrinsicValueData(direc, symbol, safety_margin, rate_of_return, timeframe):
    new_direc = direc + symbol + "/" + symbol + "_quote_table.json"
    with open(new_direc, "r") as json_file:
        data = json.load(json_file)
    # print(data)
    pe_ratio = float(data["PE Ratio (TTM)"])
    eps = float(data["EPS (TTM)"])
    gr = float(sinfo.Get5YearGrowthRate(symbol))
    current_price = float(data["Quote Price"])
    intrinsic_value = CalculateIntrinsicValue(eps, gr, rate_of_return, safety_margin, pe_ratio, timeframe)
    output = {
        "symbol": symbol,
        "current_price": current_price,
        "intrinsic_price": intrinsic_value,
        "output": 0
    }
    if(current_price > intrinsic_value):
        output["output"] = 2 # Sell
    elif(current_price < intrinsic_value):
        output["output"] = 1 # Buy
    else:
        output["output"] = 0 # Do Nothing
    return output