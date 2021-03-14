#!/usr/bin/python3

# Author: Ron Haber
# Date 21.12.2020
# This script will grab the companies chosen from individual industries and populate a csv

import os, sys
import json, csv
import numpy as np
import pandas as pd 
import yfinance as yf
import yahoo_fin.stock_info as si
import argparse
import urllib

# parser = argparse.ArgumentParser(description="Find the ideal thresholds for any currency.")
# parser.add_argument("-c", "--country", type=str, required=True, help="The country which data will be pulled from")

# args = parser.parse_args()
# country = str(args.country).upper()

def GetSP500Companies():
    company_list = si.tickers_sp500()
    return company_list

def GetNasdaqCompanies():
    company_list = si.tickers_nasdaq()
    return company_list

def GetDOWCompanies():
    company_list = si.tickers_dow()
    return company_list

def GetOtherCompanies():
    company_list = si.tickers_other()
    return company_list

def MergeLists(sp500, nasdaq, dow, other):
    first_merge = sorted(np.unique(sp500 + nasdaq))
    # second_merge = sorted(np.unique(first_merge + dow))
    final_merge = sorted(np.unique(first_merge + other)) # sorted(np.unique(second_merge + other))
    return final_merge

def GetStatistics(symbol_direc, symbol):
    # this is a pd dataframe
    stats = si.get_stats(symbol)
    json_name = symbol_direc + symbol + '_stats.json'
    stats.to_json(json_name)
    return stats

def GetQuoteTableInfo(symbol_direc, symbol):
    quote_table = si.get_quote_table(symbol)
    json_name = symbol_direc + symbol + '_quote_table.json'
    with open(json_name, 'w') as new_json:
        json.dump(quote_table, new_json)
    return quote_table

def CreateDirectoryForSymbol(direc, symbol):
    # direc is base direc for where the folder should be made
    new_direc = direc + symbol
    # print(os.path.isdir(new_direc))
    if(os.path.isdir(new_direc)):
        for f in os.listdir(new_direc):
            os.remove(os.path.join(new_direc, f))
        # return False # Temporary for the purposes of pausing the script
    else:
        os.mkdir(new_direc)
    return new_direc + '/'

def GetAllInfo(direc):
    sp500 = GetSP500Companies()
    dow = "" # GetDOWCompanies()
    nasdaq = GetNasdaqCompanies()
    other = GetOtherCompanies()
    companies = MergeLists(sp500, nasdaq, dow, other)
    i = 0.0
    size = len(companies)
    sub_direc = direc + 'Stock_Data/'
    names = []
    for company in companies:
        try:
            symbol_direc = CreateDirectoryForSymbol(sub_direc, company)
            # if(symbol_direc == False):
            #     company_details = {
            #     'Symbol': company
            #     }
            #     names.append(company_details)
            #     # names.append(company) # This will allow me to exit out if I can't run the script in one shot
            #     i += 1.0
            #     continue
            GetStatistics(symbol_direc, company)
            GetQuoteTableInfo(symbol_direc, company)
            company_details = {
                'Symbol': company
            }
            names.append(company_details)
        except Exception as e:
            # do nothing
            # print(e)
            j = 0
        i += 1.0
        UpdateProgress(i/float(size), company)
    return names

def UpdateProgress(progress, symbol):
    bar_length = 25
    status = ""
    if progress < 0:
        progress = 0
        status = "Halt...\r\n"
    if progress >= 1:
        progress = 1
        status = "Done...\r\n"
    block = int(round(bar_length*progress))
    text = "\rPercent Complete: [{0}] {1}% {2}".format( "#"*block + "-"*(bar_length-block), progress*100, symbol, " ",status)
    sys.stdout.write(text)
    sys.stdout.flush()

def WriteCompaniesToCSV(direc, companies):
    csv_file = direc + 'companies.csv'
    new_companies = list(companies)
    keys = new_companies[0].keys()
    with open(csv_file, 'w', newline='') as new_csv:
            writer = csv.DictWriter(new_csv, keys)
            writer.writeheader()
            writer.writerows(new_companies)
        # writer.writerows(companies)
    # data = pd.DataFrame(companies)
    # data.to_csv(csv_file, index=False)
    return csv_file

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

def GetAnalystInfo(symbol):
    ticker = symbol.lower()
    try:
        analysis = si.get_analysts_info(ticker)
    except:
        return ""
    return analysis
# 
# if __name__ == "__main__":
#     direc = '/home/ronhaber/Documents/Stock_Docs/'
#     companies = GetAllInfo(direc)
#     print(companies)
#     WriteCompaniesToCSV(direc, companies)