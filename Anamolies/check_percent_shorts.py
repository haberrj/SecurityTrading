#!/usr/bin/python3
# Author: Ron Haber
# Date: 30.1.2021
# This script will look through the database for the possibility of short squeezes

import os, sys
import csv, json
import datetime
import argparse
import anamoly_utils as utils
import haber_utils.utils as hu 

parser = argparse.ArgumentParser(description="Find potential ideal credit spread opportunities")
parser.add_argument("-d", "--directory", type=str, required=True, help="The directory everything will be saved in")

args = parser.parse_args()
direc = str(args.directory)

def CheckPercentShort(data):
    short_shares = data['Value']['13']
    float_shares = data['Value']['10']
    outstanding_shares = data['Value']['9']
    try:
        if(short_shares[-1] == 'M'):
            short_shares = float(short_shares[:-1]) * 1000000.0
        elif(short_shares[-1] == 'B'):
            short_shares = float(short_shares[:-1]) * 1000000000.0
        elif(short_shares[-1] == 'T'):
            short_shares = float(short_shares[:-1]) * 1000000000000.0
        else:
            short_shares = float(short_shares[:-1]) * 1000.0

        if(float_shares[-1] == 'M'):
            float_shares = float(float_shares[:-1]) * 1000000.0
        elif(float_shares[-1] == 'B'):
            float_shares = float(float_shares[:-1]) * 1000000000.0
        elif(float_shares[-1] == 'T'):
            float_shares = float(float_shares[:-1]) * 1000000000000.0
        else:
            float_shares = float(float_shares[:-1]) * 1000.0
        
        if(outstanding_shares[-1] == 'M'):
            outstanding_shares = float(outstanding_shares[:-1]) * 1000000.0
        elif(outstanding_shares[-1] == 'B'):
            outstanding_shares = float(outstanding_shares[:-1]) * 1000000000.0
        elif(outstanding_shares[-1] == 'T'):
            outstanding_shares = float(outstanding_shares[:-1]) * 1000000000000.0
        else:
            outstanding_shares = float(outstanding_shares[:-1]) * 1000.0
    except TypeError:
        return 0.0, 0.0
    except ValueError:
        return 0.0, 0.0
    short_outstanding_percent = short_shares/outstanding_shares * 100.0
    short_float_percent = short_shares/float_shares * 100.0
    return short_float_percent, short_outstanding_percent

def RunShortCheck(direc, company_csv):
    company_list = utils.GetCompanies(company_csv)
    stock_direc = direc + 'Stock_Data/'
    triggers = []
    for company in company_list:
        try:
            stats = utils.GetCompanyInfoFromJson(stock_direc, company)
        except FileNotFoundError:
            continue
        short_percent, short_outstanding_percent = CheckPercentShort(stats)
        if(short_percent >= 75 and short_outstanding_percent >= 75):
            holder = {
                'symbol': company,
                'short_percentage': short_percent
            } 
            triggers.append(holder)
    return triggers

if __name__ == "__main__":
    company_csv = direc + 'companies.csv'
    anamoly_direc = direc + 'Anamolies/Short_Percentages/'
    current_date = (datetime.datetime.now().date()).strftime('%m_%d_%Y')
    date_direc = hu.CreateNewDirec(anamoly_direc, current_date)
    output_csv = 'short_percents'
    data = RunShortCheck(direc, company_csv)
    try:
        output_doc = hu.WriteDictToCSV(date_direc, data, output_csv)
        print(output_doc, "created.")
    except TypeError:
        print("No short opportunities found")