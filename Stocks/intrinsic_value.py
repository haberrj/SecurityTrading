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
import get_stock_info as gsi
# import live_stock_analysis as lsa

parser = argparse.ArgumentParser(description="Find the ideal thresholds for any currency.")
parser.add_argument("-c", "--country", type=str, required=True, help="The country which data will be pulled from")

args = parser.parse_args()
country = str(args.country).upper()

# def RetrieveCompanySymbols(company_csv):
#     # Gets the symbols of the S&P 500 companies
#     df = pd.read_csv(company_csv)
#     companies = list(df["Symbol"])
#     return companies

def GetFurtherValuation(direc, company_csv, output_csv, safety_margin, rate_of_return, timeframe):
    companies = gsi.GetCompanySymbols(company_csv)
    print("Processing data...")
    size = len(companies)
    i = 0.0
    output = []
    for symbol in companies:
        gsi.UpdateProgress(i/size)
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
    gr = lsa.Get5YearGrowthRate(symbol)
    current_price = lsa.GetLiveStockPrice(symbol)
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


def CalculateIntrinsicValue(eps, gr, min_rr, safety_margin, pe_ratio, timeframe):
    # timeframe is time in years (to be changed later)
    if((2*gr) < pe_ratio):
        pe_ratio = 2*gr
    for i in range(1, timeframe):
        eps = eps * (1+(gr/100.00))
    value = eps * pe_ratio
    for i in range(1, timeframe):
        value = value/(1+min_rr)
    final_price = value * safety_margin
    return final_price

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

def GetDividendInformation(info_direc, company_csv, dividend_csv):
    dividend_info = []
    names = gsi.GetCompanySymbols(company_csv)
    for name in names:
        json_direc = info_direc + name + "/" + name + "_info.json"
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
                "earning_dividend_ratio": (float(data["dividendYield"])/float(data["trailingEps"])) * 100
            }
        except KeyError:
            continue
        except:
            details = {
                "name": name,
                "EPS": data["trailingEps"],
                "PE": data["trailingPE"],
                "dividend_rate": data["dividendRate"],
                "dividend_yield": data["dividendYield"],
                "earning_dividend_ratio": ""
            }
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
                current_price = price["current_price"]
                break
        details = {
            "name": name,
            "price": current_price,
            'currency': value['currency'],
            "intrinsic_value": holder,
            "intrinsic_worth": output,
            "dividend_rate": value["dividend_rate"],
            "dividend_yield": value["dividend_yield"],
            "earning_dividend_ratio": value["earning_dividend_ratio"],
            "market_cap": value['marketCap'],
            "EPS": value["EPS"],
            "PE": value["PE"],
            'peg': value['pegRatio'],
            'ebitda': value['enterpriseToEbitda'],
            'profit_margins': value['profitMargins'],
            'net_income': value['netIncomeToCommon']            

        }
        new_information.append(details)
    csv_file = WriteCSV(output_csv, new_information)
    return new_information

if __name__ == "__main__":
    direc = '/home/ronhaber/Documents/Stock_Docs/'
    if(country == "USA"):
        company_csv = direc + "nasdaq_companies.csv"
        useable_direc = direc + "American_Stock_Data/"
    elif(country == "CANADA"):
        company_csv = direc + "tsx_companies.csv"
        useable_direc = direc + "Canadian_Stock_Data/"
    elif(country == "UK"):
        company_csv = direc + "ftse350_companies.csv"
        useable_direc = direc + "British_Stock_Data/"
    elif(country == "GERMANY"):
        company_csv = direc + "german_companies.csv"
        useable_direc = direc + "German_Stock_Data/"
    intrinsic_csv = direc + 'intrinsic_values.csv'
    dividend_csv = direc + 'dividend_info.csv'
    intrinsic_values = GetFurtherValuation(useable_direc, company_csv, intrinsic_csv, 0.95, 0.12, 5)
    dividend_info, dividend_csv = GetDividendInformation(useable_direc, company_csv, dividend_csv)
    output_doc = direc + 'analysis_doc.csv'
    final_info = ConsolidateInformation(intrinsic_values, dividend_info, output_doc)