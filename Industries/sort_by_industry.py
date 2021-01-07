#!/usr/bin/python3

# Author: Ron Haber
# Date 20.12.2020
# This script will grab the companies and sort them into their relevant industries

import os, sys
import os.path
import json, csv
import haber_utils.utils as utils
import argparse
import pandas as pd
import yfinance as yf

parser = argparse.ArgumentParser(description="Fill out relevant data and separate the data into different csvs by industry")
parser.add_argument("-d", "--direc", type=str, required=True, help="The relevant directory")

args = parser.parse_args()
direc = str(args.direc)

def CheckIfFileExists(filename):
    return os.path.isfile(filename)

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
                for row in csv.DictReader(old_csv, skipinitialspace=True)]
    return data

if __name__ == "__main__":
    input_csv = direc + 'intrinsic_tech_analysis.csv'
    new_direc = utils.CreateNewDirec(direc, 'Industry_Data')
    fixed = ReadCSVAsDictList(input_csv)
    print("Sorting industries...")
    industries = CreateIndustryRelevantCSV(direc, fixed)
    print("Industries have been sorted")