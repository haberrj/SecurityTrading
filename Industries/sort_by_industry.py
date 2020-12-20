#!/usr/bin/python3

# Author: Ron Haber
# Date 20.12.2020
# This script will grab the companies and sort them into their relevant industries

import os, sys
import os.path
import json, csv
import argparse
import pandas as pd 

parser = argparse.ArgumentParser(description="Find the ideal thresholds for any currency.")
parser.add_argument("-c", "--country", type=str, required=True, help="The country which data will be pulled from")

args = parser.parse_args()
country = str(args.country).upper()

def CheckIfFileExists(filename):
    return os.path.exists(filename)

def GetCompanySymbols(company_csv):
    df = pd.read_csv(company_csv)
    companies = list(df["Symbol"])
    return companies

def ReadInfoJson(direc, symbol):
    json_file = direc + symbol + '/' + symbol + "_info.json"
    with open(json_file, 'r') as info:
        data = json.load(info)
    return data

def WriteToIndustryCSV(direc, industry, data): # industries direc
    # data must be a dictionary
    if(data == []):
        return
    keys = list(data.keys())
    filename = direc + industry + ".csv"
    if(CheckIfFileExists(filename)):
        with open(filename, 'a') as old_csv:
            writer = csv.writer(old_csv)
            writer.writerow([data['Symbol'], data['Name'], data['Price'], data['Currency'], data['Net_Income'], data['Market_Cap'], data['Profit_Margins'], 
                            data['Dividend_Rate'], data['Dividend_Yield'], data['EPS'], data['PE'], data['Ratio'], data['EBITDA'], data['PEG']])
    else:
        with open(filename, 'w') as new_csv:
            writer = csv.DictWriter(new_csv, keys)
            writer.writeheader()
            writer.writerow(data)
    return filename

def ChooseRelevantData(json_data, company):
    industry = json_data['industry']
    relevant_data = {
        'Symbol': company,
        'Name': json_data['longName'],
        'Price': json_data['regularMarketPrice'],
        'Currency': json_data['currency'],
        'Net_Income': json_data['netIncomeToCommon'],
        'Market_Cap': json_data['marketCap'],
        'Profit_Margins': json_data['profitMargins'],
        'Dividend_Rate': json_data['dividendRate'],
        'Dividend_Yield': json_data['dividendYield'],
        'EPS': json_data['trailingEps'],
        'PE': json_data['trailingPE'],
        'Ratio': json_data['shortRatio'],
        'EBITDA': json_data['enterpriseToEbitda'],
        'PEG': json_data['pegRatio']
    }
    return industry, relevant_data

def SortIndustries(direc, company_csv, stock_direc, suffix):
    industry_direc = direc + "Industries/"
    companies = GetCompanySymbols(company_csv)
    files = []
    for company in companies:
        try:
            raw_data = ReadInfoJson(stock_direc, company)
        except FileNotFoundError:
            print(company + " doesn't have stock info")
            continue
        try:
            industry, relevant_data = ChooseRelevantData(raw_data, company)
        except KeyError:
            print(company + " doesn't have sufficient stock info")
            continue
        filename = WriteToIndustryCSV(industry_direc, industry, relevant_data)
        files.append(filename)
    return files

if __name__ == "__main__":
    direc = '/home/ronhaber/Documents/Stock_Docs/'
    if(country == 'USA'):
        stock_direc = direc + 'American_Stock_Data/'
        company_csv = direc + "nasdaq_companies.csv"
        suffix = ''
    elif(country == 'UK'):
        stock_direc = direc + 'British_Stock_Data/'
        company_csv = direc + "ftse350_companies.csv"
        suffix = '.L'
    elif(country == 'CANADA'):
        stock_direc = direc + 'Canadian_Stock_Data/'
        company_csv = direc + "tsx_companies.csv"
        suffix = '.TO'
    elif(country == 'GERMANY'):
        stock_direc = direc + 'German_Stock_Data/'
        company_csv = direc + "german_companies.csv"
        suffix = '.DE'

    filenames = SortIndustries(direc, company_csv, stock_direc, suffix)
    print(filenames)
