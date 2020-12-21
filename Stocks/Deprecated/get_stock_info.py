#!/usr/bin/python3

# Author: Ron Haber
# Date 20.12.2020
# This script will grab the companies chosen from individual industries and populate a csv
# It will also grab the historical data and relevant data

import os, sys
import json, csv
import pandas as pd 
import yfinance as yf
import argparse

parser = argparse.ArgumentParser(description="Find the ideal thresholds for any currency.")
parser.add_argument("-c", "--country", type=str, required=True, help="The country which data will be pulled from")

args = parser.parse_args()
country = str(args.country).upper()

def GetCompanySymbols(company_csv):
    df = pd.read_csv(company_csv)
    companies = list(df["Symbol"])
    return companies

def GetHistoricalData(direc, symbol):
    # print("Getting Historical Prices for " + symbol + "...")
    ticker = yf.Ticker(symbol)
    price_data = ticker.history(period='max')#ticker.history(period='7d', interval='1m', actions=True, auto_adjust=True)
    price_csv_name = direc + symbol + "_Historical_Prices.csv"
    price_data.to_csv(price_csv_name, index=False)
    return price_csv_name

def GetCurrentSymbolInfo(symbol):
    ticker = yf.Ticker(symbol)
    return ticker.info

def ConfigureHistoricalData(direc, company_csv):
    # This brings the different functions together to gather data 
    # and the various calculations
    companies = GetCompanySymbols(company_csv)
    print("Processing data...")
    size = len(companies)
    i = 0.0
    for symbol in companies:
        UpdateProgress(i/float(size))
        try:
            symbol_info = GetCurrentSymbolInfo(symbol)
            new_direc = CreateDirectoryForSymbol(direc, symbol)
            # price_csv = GetHistoricalData(new_direc, symbol)
            # Will get Historical data for desired stocks
            info_json = WriteStockInfoToJson(new_direc, symbol, symbol_info)
        except Exception as e:
            # print(e)
            i += 1
            continue
        i += 1
    print("Data has been retrieved and processed!")

def CreateDirectoryForSymbol(direc, symbol):
    # direc is base direc for where the folder should be made
    new_direc = direc + symbol
    if(os.path.isdir(new_direc)):
        return new_direc + '/'
    else:
        os.mkdir(new_direc)
    return new_direc + '/'

def WriteStockInfoToJson(direc, symbol, info):
    json_file = direc + symbol + "_info.json"
    with open(json_file, "w") as new_file:
        json.dump(info, new_file, indent=4, sort_keys=True)
    return json_file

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

def AppendForeignStockNames(company_csv, suffix):
    df = pd.read_csv(company_csv)
    new_suffix = "." + suffix
    if(suffix == ''):
        return company_csv
    size = df.shape
    for i in range(size[0]):
        company = str(df.iloc[i]["Symbol"])
        if('.' in company):
            continue
        else:
            df.iloc[i]["Symbol"] = str(df.iloc[i]["Symbol"]) + new_suffix
    df.to_csv(company_csv)
    return company_csv


if __name__ == "__main__":
    direc = "/home/ronhaber/Documents/Stock_Docs/"
    if(country == "USA"):
        company_csv = direc + "nasdaq_companies.csv"
        useable_direc = direc + "American_Stock_Data/"
    elif(country == "CANADA"):
        company_csv = direc + "tsx_companies.csv"
        useable_direc = direc + "Canadian_Stock_Data/"
        suffix = "TO"
        AppendForeignStockNames(company_csv, suffix)
    elif(country == "UK"):
        company_csv = direc + "ftse350_companies.csv"
        useable_direc = direc + "British_Stock_Data/"
        suffix = "L"
        AppendForeignStockNames(company_csv, suffix)
    elif(country == "GERMANY"):
        company_csv = direc + "german_companies.csv"
        useable_direc = direc + "German_Stock_Data/"
        suffix = "DE"
        AppendForeignStockNames(company_csv, suffix)

    ConfigureHistoricalData(useable_direc, company_csv)