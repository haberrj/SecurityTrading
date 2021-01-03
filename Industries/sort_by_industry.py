#!/usr/bin/python3

# Author: Ron Haber
# Date 20.12.2020
# This script will grab the companies and sort them into their relevant industries

import os, sys
import os.path
import json, csv
import argparse
import pandas as pd
import yfinance as yf

parser = argparse.ArgumentParser(description="Fill out relevant data and separate the data into different csvs by industry")
parser.add_argument("-d", "--direc", type=str, required=True, help="The relevant directory")

args = parser.parse_args()
direc = str(args.direc)

def CheckIfFileExists(filename):
    return os.path.exists(filename)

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
    text = "\rPercent Complete: [{0}] {1}% {2}".format( "#"*block + "-"*(bar_length-block), progress*100, symbol, " ",status, "           ")
    sys.stdout.write(text)
    sys.stdout.flush()

def GetSortedInfo(filename):
    df = pd.read_csv(filename)
    values = df.T.to_dict().values() # converts to a list of dicts
    output = []
    for item in values:
        if(int(item['intrinsic_worth']) == 1):
            output.append(item)
    return output

def RequestInfo(symbol):
    symbol = str(symbol).upper()
    ticker = yf.Ticker(symbol)
    full_info = ticker.info
    details = {
        'name': full_info['longName'],
        'industry': full_info['industry'],
        'sector': full_info['sector'],
        'peg': full_info['pegRatio']
    }
    return details

def FillOutInfo(details):
    i = 0.0
    size = float(len(details))
    for row in details:
        symbol = row['symbol']
        UpdateProgress((i/size), symbol)
        info = RequestInfo(symbol)
        row['name'] = info['name']
        row['sector'] = info['sector']
        row['industry'] = info['industry']
        row['peg'] = info['peg']
        i += 1.0
    return list(details)

def WriteNewCSV(info, output_csv_file):
    keys = list(info[0].keys())
    with open(output_csv_file, 'w') as updated:
        writer = csv.DictWriter(updated, keys)
        writer.writeheader()
        writer.writerows(info)
    return output_csv_file

def SortIntoIndustries(direc, industry, info, keys):
    new_direc = direc + 'Industry_Data/'
    industry_csv = new_direc + industry + '.csv'
    if(CheckIfFileExists(industry_csv)):
        with open(industry_csv, 'a') as indus_csv:
            writer = csv.writer(indus_csv)
            writer.writerow([info['symbol'], info['name'], info['sector'], info['industry'], info['price'], info['intrinsic_value'], info['intrinsic_worth'], 
                                info['trend'], info['market_cap'], info['pe'], info['eps'], info['peg'], info['dividend'], info['dividend_yield'], info['ratio'], 
                                info['revenue'], info['revenue_per_share'], info['profit_margin'], info['profit'], info['ebitda'], info['net_income'],
                                info['cash'], info['cash_per_share'], info['operating_cash_flow'], info['free_cash_flow']])
        return ''
    else:
        with open(industry_csv, 'w') as new_csv:
            writer = csv.DictWriter(new_csv, keys)
            writer.writeheader()
            writer.writerow(info)
        return industry_csv

def CreateIndustryRelevantCSV(direc, info):
    written = []
    for row in info:
        keys = list(row.keys())
        industry = row['sector']
        output_csv = SortIntoIndustries(direc, industry, row, keys)
        written.append(output_csv)
    written.remove('')
    return written

def ReadCSVAsDictList(input_csv):
    with open(input_csv, 'r') as old_csv:
        data = [{k: value for k, value in row.items()}
                for row in csv.DictReader(old_csv, skipintialspace=True)]
    return data

if __name__ == "__main__":
    input_csv = direc + 'sorted_analysis.csv'
    fixed = ReadCSVAsDictList(input_csv)
    print("Sorting industries...")
    industries = CreateIndustryRelevantCSV(direc, fixed)
    print("Industries have been sorted")