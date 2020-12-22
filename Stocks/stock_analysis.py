#!/usr/bin/python3

# Author: Ron Haber
# Date 21.12.2020
# This script will combine the other two scripts and conduct the analysis on the stocks

import os, sys
import json, csv
import numpy as np, pandas as pd 
import yahoo_fin.stock_info as si
import argparse, urllib
# import stock_info as sinfo 
import intrinsic_value as iv

parser = argparse.ArgumentParser(description="Find the ideal thresholds for any currency.")
parser.add_argument("-d", "--directory", type=str, required=True, help="The directory everything will be saved in")
parser.add_argument("-g", "--getcompanies", type=int, required=True, help="Setting this to 1 will get the companies from a web scrape")

args = parser.parse_args()
direc = str(args.directory)
get_companies = int(args.getcompanies)

def GetCompanies(company_csv):
    with open(company_csv, 'r') as company:
        reader = csv.reader(company)
        companies = list(reader)
    return companies

def GetImportantData(stock_direc, symbol, intrinsic_data):
    symbol_direc = stock_direc + symbol + '/'
    quote_table = symbol_direc + symbol + '_quote_table.json'
    stats = symbol_direc + symbol + '_stats.json'
    with open(quote_table, 'r') as json1:
        quote_data = json.load(json1)
    with open(stats, 'r') as json2:
        stat_data = json.load(json2)
    details = {
        'symbol': symbol,
        'price': quote_data['Quote Price']
        'intrinsic_value': intrinsic_data["intrinsic_price"],
        'instrinsic_worth': intrinsic_data['output'],
        'market_cap': quote_data['Market Cap']
        'pe': quote_data['PE Ratio (TTM)'],
        'eps': quote_data['EPS (TTM)'],
        'peg': '',
        'dividend': stats['Value']["18"],
        'dividend_yield' : stats['Value']['19'],
        'ratio': stats['Value']['46'],
        'revenue': stats['Value']['34'],
        'revenue_per_share': stats['Value']['35'],
        'profit_margin': stats['Value']['30'],
        'profit': stats['Value']['37'],
        'ebitda': stats['Value']['38'],
        'net_income': stats['Value']['39'],
        'cash': stats['Value']['42'],
        'cash_per_share': stats['Value']['43'],
        'operating_cash_flow': stats['Value']['48'],
        'free_cash_flow': stats['Value']['49']
    }
    return details

def WriteCSV(csv_file, list_dicts):
    if(CheckIfFileExits(csv_file)):
        os.remove(csv_file)
    keys = list_dicts[0].keys()
    with open(csv_file, 'w') as new_csv:
        writer = csv.DictWriter(new_csv, keys)
        writer.writeheader()
        writer.writerows(list_dicts)
    return csv_file

def CheckIfFileExits(filename):
    return os.path.isfile(filename)

def AnalyzeStocks(direc, company_csv):
    stock_direc = direc + 'Stock_Data'
    csv_output = direc + 'analysis.csv'
    companies = GetCompanies(company_csv)
    print("Processing data...")
    for symbol in companies: 
        intrinsic_data = iv.GetRelevantIntrinsicValueData(stock_direc, symbol, 0.95, 0.10, 5) #95% safetey and 10% rate of return
        important_data = GetImportantData(stock_direc, symbol)
        WriteCSV(csv_output, important_data)
    return csv_output

if __name__ == "__main__":
    # direc = '/home/ronhaber/Documents/Stock_Docs/'
    if(get_companies == 1):
        companies = GetAllInfo(direc)
        company_csv = WriteCompaniesToCSV(companies)
        AnalyzeStocks(direc, company_csv)
    else:
        company_csv = direc + 'companies.csv'
        AnalyzeStocks(direc, company_csv)
    print("Complete")


