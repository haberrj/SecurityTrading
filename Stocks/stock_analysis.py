#!/usr/bin/python3

# Author: Ron Haber
# Date 21.12.2020
# This script will combine the other two scripts and conduct the analysis on the stocks

import os, sys
import json, csv
import numpy as np
import pandas as pd 
import yahoo_fin.stock_info as si
import argparse, urllib
import stock_info as sinfo 
import intrinsic_value as iv

parser = argparse.ArgumentParser(description="Find the ideal thresholds for any currency.")
parser.add_argument("-d", "--directory", type=str, required=True, help="The directory everything will be saved in")
parser.add_argument("-g", "--getcompanies", type=int, required=True, help="Setting this to 1 will get the companies from a web scrape")

args = parser.parse_args()
direc = str(args.directory)
get_companies = int(args.getcompanies)

def GetCompanies(company_csv):
    # with open(company_csv, 'r') as company:
    #     reader = csv.reader(company)
    #     companies = list(reader)
    #     print(type(companies))
    df = pd.read_csv(company_csv)
    companies = list(df["Symbol"])
    # print(companies)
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
        'name': '',
        'sector': '',
        'industry': '',
        'price': quote_data['Quote Price'],
        'intrinsic_value': intrinsic_data["intrinsic_price"],
        'intrinsic_worth': intrinsic_data['output'],
        'trend': '',
        'market_cap': quote_data['Market Cap'],
        'pe': quote_data['PE Ratio (TTM)'],
        'eps': quote_data['EPS (TTM)'],
        'peg': '',
        'dividend': stat_data['Value']['18'],
        'dividend_yield' : stat_data['Value']['19'],
        'ratio': stat_data['Value']['46'],
        'revenue': stat_data['Value']['34'],
        'revenue_per_share': stat_data['Value']['35'],
        'profit_margin': stat_data['Value']['30'],
        'profit': stat_data['Value']['37'],
        'ebitda': stat_data['Value']['38'],
        'net_income': stat_data['Value']['39'],
        'cash': stat_data['Value']['42'],
        'cash_per_share': stat_data['Value']['43'],
        'operating_cash_flow': stat_data['Value']['48'],
        'free_cash_flow': stat_data['Value']['49']
    }
    return details

def WriteCSV(csv_file, list_dicts):
    if(CheckIfFileExits(csv_file)):
        with open(csv_file, 'a') as old_csv:
            writer = csv.writer(old_csv)
            writer.writerow([list_dicts['symbol'], list_dicts['name'], list_dicts['sector'], list_dicts['industry'], list_dicts['price'], list_dicts['intrinsic_value'],
                            list_dicts['intrinsic_worth'], list_dicts['trend'], list_dicts['market_cap'], list_dicts['pe'], list_dicts['eps'], list_dicts['peg'], list_dicts['dividend'], 
                            list_dicts['dividend_yield'], list_dicts['ratio'], list_dicts['revenue'], list_dicts['revenue_per_share'], list_dicts['profit_margin'], 
                            list_dicts['ebitda'], list_dicts['net_income'], list_dicts['cash'], list_dicts['cash'], list_dicts['cash_per_share'], 
                            list_dicts['operating_cash_flow'], list_dicts['free_cash_flow']])
    else:
        keys = list_dicts.keys()
        with open(csv_file, 'w') as new_csv:
            writer = csv.DictWriter(new_csv, keys)
            writer.writeheader()
            writer.writerow(list_dicts)
    return csv_file

def CheckIfFileExits(filename):
    return os.path.isfile(filename)

def AnalyzeStocks(direc, company_csv):
    stock_direc = direc + 'Stock_Data/'
    csv_output = direc + 'analysis.csv'
    companies = GetCompanies(company_csv)
    written_values = []
    if(CheckIfFileExits(csv_output)):
        # use a pandas dataframe here to collect the already written values
        df = pd.read_csv(csv_output)
        written_values = list(df['symbol'])
    size = float(len(companies))
    i = 0.0
    print("Processing data...")
    for symbol in companies: 
        i += 1
        sinfo.UpdateProgress(i/size, symbol)
        # if(symbol in written_values):
        #     # print(symbol + " already found")
        #     continue
        if(str(symbol) == 'nan'):
            continue
        try:
            intrinsic_data = iv.GetRelevantIntrinsicValueData(stock_direc, symbol, 0.95, 0.10, 5) #95% safety and 10% rate of return
            important_data = GetImportantData(stock_direc, symbol, intrinsic_data)
        except KeyError:
            continue
        except ValueError:
            continue
        except FileNotFoundError:
            continue
        except AttributeError:
            continue
        # print(symbol)
        WriteCSV(csv_output, important_data)
    return csv_output

def CreateTopDirec(direc, name):
    new_name = direc + name
    if(os.path.isdir(new_name)):
        return
    else:
        os.mkdir(new_name)
    return new_name

if __name__ == "__main__":
    # direc = '/home/ronhaber/Documents/Stock_Docs/'
    if(get_companies == 1):
        new_direc = CreateTopDirec(direc, 'Stock_Data')
        companies = sinfo.GetAllInfo(direc)
        company_csv = sinfo.WriteCompaniesToCSV(direc, companies)
        print("Stock retrival complete")
    else:
        company_csv = direc + 'companies.csv'
    AnalyzeStocks(direc, company_csv)
    print("Intrinsic analysis complete")