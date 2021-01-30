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
    short_percent = data['Value']['15']
    try:
        short_percent = short_percent[:-1]
    except TypeError:
        return 0.0
    try:
        short_percent = float(short_percent)
    except ValueError:
        return 0.0
    return short_percent

def RunShortCheck(direc, company_csv):
    company_list = utils.GetCompanies(company_csv)
    stock_direc = direc + 'Stock_Data/'
    triggers = []
    for company in company_list:
        try:
            stats = utils.GetCompanyInfoFromJson(stock_direc, company)
        except FileNotFoundError:
            continue
        short_percent = CheckPercentShort(stats)
        if(short_percent >= 75):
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
    output_csv = 'short_percents.csv'
    data = RunShortCheck(direc, company_csv)
    try:
        output_doc = hu.WriteDictToCSV(date_direc, data, output_csv)
        print(output_doc, "created.")
    except IndexError:
        print("No short opportunities found")