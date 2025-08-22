#!/usr/bin/env python3
"""
EDF Conversion Module
Convert EEG data from extracted .dat files to EDF format
This module provides functionality to:
1. Load EEG data from .dat files created by process_and_save_data
2. Apply filters and convert to EDF format
3. Support both old and new channel configurations
"""

import os
import sys
import datetime
import numpy as np
import pyedflib
import scipy
import pandas as pd
import warnings

# Suppress all UserWarnings from pyedflib.highlevel
warnings.filterwarnings("ignore", module="pyedflib.highlevel", category=UserWarning)

# Filter parameters
notch_filter_fc = 50
notch_filter_q = 10

def notch_filter(data, fs, stop_fs=notch_filter_fc, Q=notch_filter_q):
    """Apply notch filter to remove power line interference"""
    b, a = scipy.signal.iirnotch(stop_fs, Q, fs)
    y = scipy.signal.filtfilt(b, a, data)
    return y

def butter_bandpass_filter(data, lowcut, highcut, fs, order=1):
    """Apply Butterworth bandpass filter"""
    b, a = scipy.signal.butter(order, [lowcut, highcut], btype='band', fs=fs)
    y = scipy.signal.filtfilt(b, a, data)
    return y

def common_filter(raw_signal):
    """Apply common filter combination: bandpass and notch filters"""
    f_signal = butter_bandpass_filter(raw_signal, 0.5, 62, 125, 2)
    f_signal = notch_filter(f_signal, 125, 50, 10)
    f_signal = notch_filter(f_signal, 125, 25, 5)
    return f_signal

def load_eeg_from_dat(extracted_folder, sensor='eeg'):
    """
    Load EEG data from .dat file in extracted folder
    
    Args:
        extracted_folder (str): Path to extracted folder (e.g., './extracted_RAW_DATA_...')
        sensor (str): Sensor type, defaults to 'eeg'
    
    Returns:
        tuple: (data_array, start_time) where data_array is numpy array and start_time is timestamp
    """
    sensor_folders = {
        'eeg': 'EEG2', 'imu': 'IMU2', 'ppg': 'PPG2', 'hr': 'HR', 'spo2': 'SPO2'
    }
    
    sensor_folder = sensor_folders.get(sensor, sensor.upper())
    sensor_path = os.path.join(extracted_folder, sensor_folder)
    dat_filename = f"{sensor}_full_data.dat"
    dat_filepath = os.path.join(sensor_path, dat_filename)
    
    if not os.path.exists(dat_filepath):
        raise FileNotFoundError(f"Data file not found: {dat_filepath}")
    
    # Load data from .dat file
    # Assuming the data is stored as float64 and has shape (n_samples, n_channels)
    data = np.fromfile(dat_filepath, dtype=np.float64)
    
    # Reshape data - need to determine the correct shape
    # For EEG, typically 7 columns: [ch1, ch2, ch3, ch4, ch5, ch6, timestamp]
    # For IMU/PPG, typically 4 columns: [ch1, ch2, ch3, timestamp]
    if sensor == 'eeg':
        expected_columns = 7
    elif sensor in ['imu', 'ppg']:
        expected_columns = 4
    else:
        expected_columns = 2  # HR, SPO2
    
    if len(data) % expected_columns != 0:
        raise ValueError(f"Data length {len(data)} is not divisible by {expected_columns}")
    
    n_samples = len(data) // expected_columns
    data = data.reshape(n_samples, expected_columns)
    
    # Extract start time from first timestamp
    start_time = data[0, -1] if data.shape[1] > 0 else 0
    
    return data, start_time

def edf_from_extracted_eeg(extracted_folder, edf_file_name, is_apply_filter=True, old_mode=False):
    """
    Convert EEG data from extracted .dat file to EDF format
    
    Args:
        extracted_folder (str): Path to extracted folder
        edf_file_name (str): Output EDF file path
        is_apply_filter (bool): Whether to apply filters
        old_mode (bool): Use old channel configuration
    
    Returns:
        bool: True if conversion successful
    """
    print(f"🔄 Loading EEG data from extracted folder: {extracted_folder}")
    
    try:
        arr, time_start = load_eeg_from_dat(extracted_folder, 'eeg')
        print(f"✅ Loaded EEG data: shape {arr.shape}, start time: {time_start}")
    except Exception as e:
        print(f"❌ Error loading EEG data: {str(e)}")
        return False
    
    if len(arr) == 0:
        print(f"❌ No EEG data found")
        return False
    
    # Configure EEG channels based on mode
    if old_mode:
        arr[0, 2] += 1
        arr[0, -1] += 1
        channel_names = [
            'ch1_LF5-FpZ', 'ch2_OTE_L-FpZ', 'ch3_BE_L-FpZ', 'ch4_RF6-FpZ',
            'ch5_OTE_R-FpZ', 'ch6_BE_R-FpZ'
        ]
    else:
        # Use only 4 channels for new mode
        if arr.shape[1] >= 4:
            arr = arr[:, [0, 1, 3, 4]]  # Select specific channels
            channel_names = ['LF-FpZ', 'OTE_L-FpZ', 'RF-FpZ', 'OTE_R-FpZ']
        else:
            print(f"❌ EEG data has insufficient channels: {arr.shape[1]}")
            return False
    
    # Create EDF header
    patientID = 'noname'
    start_date = datetime.datetime.fromtimestamp(time_start)
    header = pyedflib.highlevel.make_header(
        patientname=patientID,
        sex='male',  # Changed from 'gender' to 'sex' to fix deprecation warning
        startdate=start_date
    )
    
    # Create signal headers
    frequency = 125  # Sampling frequency
    channel_map = {cname: idx for idx, cname in enumerate(channel_names)}
    signal_headers = [''] * len(channel_map)
    
    data_raw = []
    for cname, idx in channel_map.items():
        if is_apply_filter:
            physical_min = -30000
            physical_max = 30000
            chnl_data = np.clip(common_filter(arr.T[idx]), physical_min, physical_max)
            prefilter = "HP:0.1Hz N:50Hz N:25Hz"
        else:
            chnl_data = arr.T[idx]
            physical_min = np.floor(np.min(arr.T[idx]))
            physical_max = np.ceil(np.max(arr.T[idx]))
            prefilter = ''
        
        signal_headers[idx] = {
            'label': cname,
            'sample_frequency': frequency,
            'dimension': 'uV',  # EEG always uses uV
            'physical_min': physical_min,
            'physical_max': physical_max,
            'digital_min': -32767,
            'digital_max': 32767,
            'transducer': '',
            'prefilter': prefilter
        }
        
        data_raw.append(chnl_data)
    
    # Create output directory if it doesn't exist
    output_dir = os.path.dirname(edf_file_name)
    if output_dir and not os.path.exists(output_dir):
        os.makedirs(output_dir)
        print(f"📁 Created output directory: {output_dir}")
    
    # Write EDF file
    print(f"💾 Writing EDF file: {edf_file_name}")
    success = pyedflib.highlevel.write_edf(
        edf_file_name,
        data_raw, 
        signal_headers, 
        header
    )
    
    if success:
        print(f"✅ EDF file successfully created: {edf_file_name}")
        print(f"📊 Data shape: {arr.shape}, Channels: {len(channel_names)}")
    else:
        print(f"❌ Failed to create EDF file: {edf_file_name}")
    
    return success

def edf_from_eeg_bin_folder(prefix, edf_file_name, is_apply_filter=True, old_mode=False, cache_folder='./cache/', added_data=None):
    """
    Legacy function: Download binary file from S3 to local cache and convert to edf
    Kept for backward compatibility
    """
    print("⚠️  This function is deprecated. Use edf_from_extracted_eeg() instead.")
    return False

if __name__ == '__main__':
    # Example usage with extracted folder
    extracted_folder = "./extracted_RAW_DATA_F24AUN05FX1U_1753868352000"
    
    # Extract session ID from folder name and create EDF filename
    if os.path.exists(extracted_folder):
        # Extract session ID from folder name using optimized logic
        folder_name = os.path.basename(extracted_folder)
        print(f"🔍 Debug: Folder name = '{folder_name}'")
        
        # Split by '_' and take last 2 elements
        parts = folder_name.split('_')
        print(f"🔍 Debug: Split parts = {parts}")
        
        if len(parts) >= 2:
            # Take last 2 elements and join with '_'
            session_id = '_'.join(parts[-2:])
            print(f"🔍 Debug: Last 2 parts -> Session ID = '{session_id}'")
        else:
            # If less than 2 parts, use entire folder name
            session_id = folder_name
            print(f"🔍 Debug: Less than 2 parts -> Session ID = '{session_id}'")
        
        # Create EDF filename inside the extracted folder
        edf_file_name = os.path.join(extracted_folder, f"{session_id}.edf")
        
        print(f"🔄 Converting EEG data from: {extracted_folder}")
        print(f"📁 Output EDF file: {edf_file_name}")
        
        try:
            success = edf_from_extracted_eeg(extracted_folder, edf_file_name, is_apply_filter=True, old_mode=False)
            if success:
                print("🎉 Conversion completed successfully!")
            else:
                print("❌ Conversion failed!")
        except Exception as e:
            print(f"❌ Error: {str(e)}")
    else:
        print(f"❌ Extracted folder not found: {extracted_folder}")
        print("💡 Please run process_and_save_data first to extract the data.")
    
    
