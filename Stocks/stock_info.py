#!/usr/bin/python3

# Author: Ron Haber
# Date 2.11.2020
# This script will be used to get data on the S&P 500 Companies
# and provide fundamental analysis on them accordingly

import os, sys
import json, csv
import pandas as pd 
import yfinance as yf
import argparse


def GetSP500Companies(direc, name):
    # Retrieves a list of the current S&P 500 companies
    sp_url = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
    sp = pd.read_html(sp_url, header=0)[0] # returns a list for each table
    csv_name = direc + name + ".csv"
    sp.to_csv(csv_name, index=False)
    return csv_name

def RetrieveCompanySymbols(company_csv):
    # Gets the symbols of the S&P 500 companies
    df = pd.read_csv(company_csv)
    companies = list(df["Symbol"])
    return companies

def GetSP500HistoricalData(direc, symbol):
    # Gets the Historical 1 minute price list of a requested symbol
    print("Getting Historical Prices for " + symbol + "...")
    ticker = yf.Ticker(symbol)
    price_data = ticker.history(period='7d', interval='1m', actions=True, auto_adjust=True)
    price_csv_name = direc + symbol + "_Historical_Prices.csv"
    price_data.to_csv(price_csv_name, index=False)
    return price_csv_name

def GetCurrentSymbolInfo(symbol):
    ticker = yf.Ticker(symbol)
    return ticker.info

def ConfigureHistoricalData(direc, company_csv):
    # This brings the different functions together to gather data 
    # and the various calculations
    companies = RetrieveCompanySymbols(company_csv)
    print("Processing data...")
    size = len(companies)
    i = 0.0
    for symbol in companies:
        UpdateProgress(i/float(size))
        try:
            symbol_info = GetCurrentSymbolInfo(symbol)
            new_direc = CreateDirectoryForSymbol(direc, symbol)
            price_csv = GetSP500HistoricalData(new_direc, symbol)
            info_json = WriteStockInfoToJson(new_direc, symbol, symbol_info)
        except:
            continue
        i += 1
    print("Data has been retrieved and processed!")

def GetFurtherValuation(direc, company_csv, output_csv, safety_margin, rate_of_return, timeframe):
    companies = RetrieveCompanySymbols(company_csv)
    print("Processing data...")
    size = len(companies)
    i = 0.0
    output = []
    for symbol in companies:
        UpdateProgress(i/size)
        i += 1
        try:
            data = GetRelevantIntrinsicValueData(direc, symbol, safety_margin, rate_of_return, timeframe)
            output.append(data)
            AppendPriceCSV(output_csv, data)
        except:
            continue
    return output

def GetRelevantIntrinsicValueData(direc, symbol, safety_margin, rate_of_return, timeframe):
    new_direc = direc + symbol + "/" + symbol + "_info.json"
    with open(new_direc, "r") as json_file:
        data = json.load(json_file)
    t_pe_ratio = data["trailingPE"]
    f_pe_ratio = data["forwardPE"]
    if(t_pe_ratio > f_pe_ratio): # Take the lower of the 2
        pe_ratio = f_pe_ratio
    else:
        pe_ratio = t_pe_ratio
    eps = data["trailingEps"]
    future_eps = data["forwardEps"]
    gr = CalculateYearlyGrowthRate(eps, future_eps)
    current_price = GetLastStockPrice(symbol.upper())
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

def CalculateYearlyGrowthRate(current, future):
    amount = future/current
    return (1.0 - amount)

def WriteStockInfoToJson(direc, symbol, info):
    json_file = direc + symbol + "_info.json"
    with open(json_file, "w") as new_file:
        json.dump(info, new_file, indent=4, sort_keys=True)
    return json_file

def CalculateIntrinsicValue(eps, gr, min_rr, safety_margin, pe_ratio, timeframe):
    # timeframe is time in years (to be changed later)
    if((200*gr) < pe_ratio):
        pe_ratio = 200*gr
    for i in range(1, timeframe):
        eps = eps * (1+gr)
    value = eps * pe_ratio
    for i in range(1, timeframe):
        value = value/(1+min_rr)
    final_price = value * safety_margin
    return final_price

def CreateDirectoryForSymbol(direc, symbol):
    # direc is base direc for where the folder should be made
    new_direc = direc + symbol
    if(os.path.isdir(new_direc)):
        return new_direc + '/'
    else:
        os.mkdir(new_direc)
    return new_direc + '/'

def UpdateProgress(progress):
    bar_length = 25
    status = ""
    if progress < 0:
        progress = 0
        status = "Halt...\r\n"
    if progress >= 1:
        progress = 1
        status = "Done...\r\n"
    block = int(round(bar_length*progress))
    text = "\rPercent Complete: [{0}] {1}% {2}".format( "#"*block + "-"*(bar_length-block), progress*100, status)
    sys.stdout.write(text)
    sys.stdout.flush()

def AppendPriceCSV(csv_file, details):
    keys = list(details.keys())
    if(CheckIfFileExits(csv_file)):
        with open(csv_file,'a') as old_csv:
            writer = csv.writer(old_csv)
            writer.writerow([details["symbol"], details["current_price"], details["intrinsic_price"], details["output"]])
    else:
        with open(csv_file, 'w') as new_csv:
            writer = csv.DictWriter(new_csv, keys)
            writer.writeheader()
            writer.writerow(details)

def CheckIfFileExits(filename):
    return os.path.isfile(filename)

def GetValueableStocks(intrinsic_csv):
    output = []
    with open(intrinsic_csv, "r") as csv_file:
        stock_file = csv.DictReader(csv_file)
        for row in stock_file:
            if(row["output"] != "1"):
                continue
            details = {
            "symbol": row["symbol"],
            "intrinsic_value": float("{:0.0{}f}".format(float(row["intrinsic_price"]), 2))
            }
            output.append(details)
    return output

def GetCompanyNames(company_csv):
    names = []
    with open(company_csv, "r") as company_file:
         stock_file = csv.DictReader(company_file)
         for row in stock_file:
             names.append(row["Symbol"])
    return names

def GetDividendInformation(info_direc, company_csv, dividend_csv):
    dividend_info = []
    names = GetCompanyNames(company_csv)
    for name in names:
        json_direc = info_direc + "Stock_Data/" + name + "/" + name + "_info.json"
        try:
            with open(json_direc, "r") as json_file:
                data = json.load(json_file)
        except FileNotFoundError:
            print("No json available for ", name)
        try:
            details = {
                "name": name,
                "EPS": data["trailingEps"],
                "PE": data["trailingPE"],
                "dividend_rate": data["dividendRate"],
                "dividend_yield": data["dividendYield"],
                "earning_dividend_ratio": ((float(data["trailingEps"]) - float(data["dividendRate"]))/float(data["trailingEps"])) * 100
            }
        except:
            continue
        dividend_info.append(details)
    csv_file = WriteCSV(dividend_csv, dividend_info)
    return dividend_info, csv_file

def WriteCSV(csv_file, list_dicts):
    if(CheckIfFileExits(csv_file)):
        os.remove(csv_file)
    keys = list_dicts[0].keys()
    with open(csv_file, 'w') as new_csv:
        writer = csv.DictWriter(new_csv, keys)
        writer.writeheader()
        writer.writerows(list_dicts)
    return csv_file

def ConsolidateInformation(intrinsic_values, dividend_values, output_csv):
    new_information = []
    for value in dividend_values:
        holder = ""
        output = 0
        name = value["name"]
        for price in intrinsic_values:
            if(name == price["symbol"]):
                holder = price["intrinsic_price"]
                output = price["output"]
                break
        details = {
            "name": name,
            "price": GetLastStockPrice(name.upper()),
            "EPS": value["EPS"],
            "PE": value["PE"],
            "dividend_rate": value["dividend_rate"],
            "dividend_yield": value["dividend_yield"],
            "earning_dividend_ratio": value["earning_dividend_ratio"],
            "intrinsic_value": holder,
            "intrinsic_worth": output
        }
        new_information.append(details)
    csv_file = WriteCSV(output_csv, new_information)
    return new_information

def GetLastStockPrice(symbol):
    ticker_yahoo = yf.Ticker(symbol)
    data = ticker_yahoo.history()
    last_quote = (data.tail(1)['Close'].iloc[0])
    return last_quote

parser = argparse.ArgumentParser(description="Get relevant stock info.")
parser.add_argument("-d", "--home", type=str, required=True, help="The directory for artifacts")
args = parser.parse_args()
direc = str(args.home)

home = direc + "Stock_Docs/"
stock_dir = home + "Stock_Data/"
dividend_csv = direc + "Stock_Docs/dividend_info.csv"
price_csv = direc + "Stock_Docs/intrinsic_values.csv"
output_csv = direc + "Stock_Docs/output_info.csv"
company_csv = home + "SP500_Companies.csv"
if(CheckIfFileExits(price_csv)):
    os.remove(price_csv)
# company_csv = GetSP500Companies(home, "SP500_Companies")
# ConfigureHistoricalData(stock_dir, company_csv)
# ConsolidatePrices(stock_dir, company_csv, price_csv, 0.50, 0.30, 5)
intrinsic_values = GetFurtherValuation(stock_dir, company_csv, price_csv, 0.50, 0.15, 5)
dividend_info, dividend_csv = GetDividendInformation(home, company_csv, dividend_csv)
final_info = ConsolidateInformation(intrinsic_values, dividend_info, output_csv)