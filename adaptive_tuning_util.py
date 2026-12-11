import sys
import diamond_music_utils as dmu
import numpy as np
from fractions import Fraction
rng = np.random.default_rng()
import os
import functools
import threading
import math
import multiprocessing as mp
import music21 as m21
import logging
from collections import defaultdict, Counter
from itertools import count, combinations, permutations

# logging.debug(f'...') builds its message whether or not anything will
# print it, and the f-strings in the tuning hot path format numpy arrays and
# build Fractions by way of limit_format.  That cost about half the run time
# of a chorale with logging off, so the four hot functions ask first.
def _debugging():
    """True when DEBUG messages will actually be emitted."""
    return logging.getLogger().isEnabledFor(logging.DEBUG)

def set_accidentals(flats):
    """Generate an array of note names with either flats or sharps."""
    if flats: 
        keys = np.array(['C♮', 'D♭', 'D♮', 'E♭', 'E♮', 'F♮', 'G♭', 'G♮', 'A♭', 'A♮', 'B♭', 'B♮'])
    else: keys = np.array(['C♮', 'C♯', 'D♮', 'D♯', 'E♮', 'F♮', 'F♯', 'G♮', 'G♯', 'A♮', 'A♯', 'B♮'])
    return keys

def windows_compliant_filename(filename):
    """Replace Windows-incompatible characters in a filename."""
    replacements = {
        ":": "_",
        "?": "",
        "/": "-"
    }
    for char, replacement in replacements.items():
        filename = filename.replace(char, replacement)
    return filename

# this is a dictionary of all the instruments that will be used in the piece. It keeps track of their names, what voice number in the csound input file to use for the instrument, time_tracker_number, which stores the total duration of all the notes added to the instrument so far, volume_factor, which increases the volume of all notes by a fixed amount, the minimum and maximum octaves to limit the octaves used. It has no relationship to the use of sections in the WreckingCrew.ipynb. 

# "time_tracker_number" value is reset at the end of the function to consecutive numbers 0-n
def init_voice_time():
    """
    Initialize a dictionary of all instruments/voices with their configuration.

    Each instrument entry contains:
    - full_name: Human-readable name
    - start: Starting offset (typically 0)
    - csound_voice: Voice number for Csound input file
    - time_tracker_number: Sequential number (0-n) assigned at end of function
    - volume_factor: Volume adjustment offset
    - min_oct: Minimum octave for this instrument
    - max_oct: Maximum octave for this instrument
    """
    voice_time = { 
            "fing1": {"full_name": "finger piano 1", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing2": {"full_name": "finger piano 2", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing3": {"full_name": "finger piano 3", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing4": {"full_name": "finger piano 4", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing5": {"full_name": "finger piano 5", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing6": {"full_name": "finger piano 6", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing7": {"full_name": "finger piano 7", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing8": {"full_name": "finger piano 8", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing9": {"full_name": "finger piano 9", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing10": {"full_name": "finger piano 10", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing11": {"full_name": "finger piano 11", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing12": {"full_name": "finger piano 12", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing13": {"full_name": "finger piano 13", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing14": {"full_name": "finger piano 14", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing15": {"full_name": "finger piano 15", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing16": {"full_name": "finger piano 16", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing17": {"full_name": "finger piano 17", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            "fing18": {"full_name": "finger piano 18", "start": 0, "csound_voice": 1,"time_tracker_number": 0,  "volume_factor": -2, "min_oct": 2, "max_oct": 7},
            
            "bfin1": {"full_name": "bass finger piano 1", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "bfin2": {"full_name": "bass finger piano 2", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "bfin3": {"full_name": "bass finger piano 3", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "bfin4": {"full_name": "bass finger piano 4", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "bfin5": {"full_name": "bass finger piano 5", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "bfin6": {"full_name": "bass finger piano 6", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "bfin7": {"full_name": "bass finger piano 7", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "bfin8": {"full_name": "bass finger piano 8", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "bfin9": {"full_name": "bass finger piano 9", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "bfin10": {"full_name": "bass finger piano 10", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "bfin11": {"full_name": "bass finger piano 11", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},"bfin12": {"full_name": "bass finger piano 12", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "bfin13": {"full_name": "bass finger piano 13", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "bfin14": {"full_name": "bass finger piano 14", "start": 0, "csound_voice": 24,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},

            "vlip1": {"full_name": "violin pizzicato1", "start": 0, "csound_voice": 2,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 3, "max_oct": 7},
            "vlip2": {"full_name": "violin pizzicato2", "start": 0, "csound_voice": 2,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 3, "max_oct": 7},
            "vlap1": {"full_name": "viola pizzicato1", "start": 0, "csound_voice": 3,"time_tracker_number": 0,  "volume_factor": 1, "min_oct":  2, "max_oct": 6},
            "celp1": {"full_name": "cello pizzicato1", "start": 0, "csound_voice": 4,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "vlip3": {"full_name": "violin pizzicato3", "start": 0, "csound_voice": 2,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 3, "max_oct": 7},
            "vlip4": {"full_name": "violin pizzicato4", "start": 0, "csound_voice": 2,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 3, "max_oct": 7},
            "vlap2": {"full_name": "viola pizzicato2", "start": 0, "csound_voice": 3,"time_tracker_number": 0,  "volume_factor": 1, "min_oct":  2, "max_oct": 6},
            "celp2": {"full_name": "cello pizzicato2", "start": 0, "csound_voice": 4,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},

            "mari1": {"full_name": "marimba1", "start": 0, "csound_voice": 5,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 7},
            "mari2": {"full_name": "marimba2", "start": 0, "csound_voice": 5,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},
            "mari3": {"full_name": "marimba3", "start": 0, "csound_voice": 5,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 7},
            "mari4": {"full_name": "marimba4", "start": 0, "csound_voice": 5,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},
            "mari5": {"full_name": "marimba5", "start": 0, "csound_voice": 5,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 7},
            "mari6": {"full_name": "marimba6", "start": 0, "csound_voice": 5,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},
            "mari7": {"full_name": "marimba7", "start": 0, "csound_voice": 5,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 7},
            "mari8": {"full_name": "marimba8", "start": 0, "csound_voice": 5,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},
            
            "xylp1": {"full_name": "xylophone1", "start": 0, "csound_voice": 6,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 4, "max_oct": 7},
            "vibp1": {"full_name": "vibraphone1", "start": 0, "csound_voice": 7,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 4, "max_oct": 7},
            "harp1": {"full_name": "harp1", "start": 0, "csound_voice": 8,"time_tracker_number": 0,  "volume_factor": 2, "min_oct": 3, "max_oct": 7},

            
            "ebss1": {"full_name": "Ernie Ball Super Slinky1", "start": 0, "csound_voice": 21,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "ebss2": {"full_name": "Ernie Ball Super Slinky2", "start": 0, "csound_voice": 21,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "ebss3": {"full_name": "Ernie Ball Super Slinky3", "start": 0, "csound_voice": 21,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "ebss4": {"full_name": "Ernie Ball Super Slinky4", "start": 0, "csound_voice": 21,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "ebss5": {"full_name": "Ernie Ball Super Slinky5", "start": 0, "csound_voice": 21,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "ebss6": {"full_name": "Ernie Ball Super Slinky6", "start": 0, "csound_voice": 21,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "ebss7": {"full_name": "Ernie Ball Super Slinky7", "start": 0, "csound_voice": 21,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "ebss8": {"full_name": "Ernie Ball Super Slinky8", "start": 0, "csound_voice": 21,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "long1": {"full_name": "long string1", "start": 0, "csound_voice": 22,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "long2": {"full_name": "long string2", "start": 0, "csound_voice": 22,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "long3": {"full_name": "long string3", "start": 0, "csound_voice": 22,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "long4": {"full_name": "long string4", "start": 0, "csound_voice": 22,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "long5": {"full_name": "long string5", "start": 0, "csound_voice": 22,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "long6": {"full_name": "long string6", "start": 0, "csound_voice": 22,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "long7": {"full_name": "long string7", "start": 0, "csound_voice": 22,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "long8": {"full_name": "long string8", "start": 0, "csound_voice": 22,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "stri1": {"full_name": "original string1", "start": 0, "csound_voice": 23,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "stri2": {"full_name": "original string2", "start": 0, "csound_voice": 23,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "stri3": {"full_name": "original string3", "start": 0, "csound_voice": 23,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "stri4": {"full_name": "original string4", "start": 0, "csound_voice": 23,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "stri5": {"full_name": "original string5", "start": 0, "csound_voice": 23,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "stri6": {"full_name": "original string6", "start": 0, "csound_voice": 23,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "stri7": {"full_name": "original string7", "start": 0, "csound_voice": 23,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            "stri8": {"full_name": "original string8", "start": 0, "csound_voice": 23,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 7},
            
            "vlim1": {"full_name": "violin martele1", "start": 0, "csound_voice": 9,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "vlim2": {"full_name": "violin martele2", "start": 0, "csound_voice": 9,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "vlim3": {"full_name": "violin martele3", "start": 0, "csound_voice": 9,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "vlim4": {"full_name": "violin martele4", "start": 0, "csound_voice": 9,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "vlam1": {"full_name": "viola martele1", "start": 0, "csound_voice": 10,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 5},
            "vlam2": {"full_name": "viola martele2", "start": 0, "csound_voice": 10,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},
            "celm1": {"full_name": "cello martele1", "start": 0, "csound_voice": 11,"time_tracker_number": -1,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},
            "celm2": {"full_name": "cello martele2", "start": 0, "csound_voice": 11,"time_tracker_number": -1,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},

            "clar1": {"full_name": "clarinet1", "start": 0, "csound_voice": 13,"time_tracker_number": 0,  "volume_factor": -1, "min_oct": 3, "max_oct": 6},
            "clar2": {"full_name": "clarinet2", "start": 0, "csound_voice": 13,"time_tracker_number": 0,  "volume_factor": -1, "min_oct": 3, "max_oct": 6},
            "clar3": {"full_name": "clarinet3", "start": 0, "csound_voice": 13,"time_tracker_number": 0,  "volume_factor": -1, "min_oct": 3, "max_oct": 6},
            "clar4": {"full_name": "clarinet4", "start": 0, "csound_voice": 13,"time_tracker_number": 0,  "volume_factor": -1, "min_oct": 2, "max_oct": 6},
            "clar5": {"full_name": "clarinet5", "start": 0, "csound_voice": 13,"time_tracker_number": 0,  "volume_factor": -1, "min_oct": 3, "max_oct": 6},
            "clar6": {"full_name": "clarinet6", "start": 0, "csound_voice": 13,"time_tracker_number": 0,  "volume_factor": -1, "min_oct": 2, "max_oct": 5},
            "clar7": {"full_name": "clarinet7", "start": 0, "csound_voice": 13,"time_tracker_number": 0,  "volume_factor": -1, "min_oct": 3, "max_oct": 6},
            "clar8": {"full_name": "clarinet8", "start": 0, "csound_voice": 13,"time_tracker_number": 0,  "volume_factor": -1, "min_oct": 3, "max_oct": 6},
            "clar9": {"full_name": "clarinet9", "start": 0, "csound_voice": 13,"time_tracker_number": 0,  "volume_factor": -1, "min_oct": 3, "max_oct": 6},
            "flut1": {"full_name": "flute1", "start": 0, "csound_voice": 14,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "flut2": {"full_name": "flute2", "start": 0, "csound_voice": 14,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6}, 
            "flut3": {"full_name": "flute3", "start": 0, "csound_voice": 14,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6}, 
            "flut4": {"full_name": "flute4", "start": 0, "csound_voice": 14,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "flut5": {"full_name": "flute5", "start": 0, "csound_voice": 14,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 4, "max_oct": 6},
            "flut6": {"full_name": "flute6", "start": 0, "csound_voice": 14,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "flut7": {"full_name": "flute7", "start": 0, "csound_voice": 14,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "flut8": {"full_name": "flute8", "start": 0, "csound_voice": 14,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 4, "max_oct": 6},
            "flut9": {"full_name": "flute9", "start": 0, "csound_voice": 14,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6}, 
            "oboe1": {"full_name": "oboe1", "start": 0, "csound_voice": 15,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "oboe2": {"full_name": "oboe2", "start": 0, "csound_voice": 15,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "oboe3": {"full_name": "oboe3", "start": 0, "csound_voice": 15,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "oboe4": {"full_name": "oboe4", "start": 0, "csound_voice": 15,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "oboe5": {"full_name": "oboe5", "start": 0, "csound_voice": 15,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 5},
            "oboe6": {"full_name": "oboe6", "start": 0, "csound_voice": 15,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "oboe7": {"full_name": "oboe7", "start": 0, "csound_voice": 15,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "oboe8": {"full_name": "oboe8", "start": 0, "csound_voice": 15,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 5},
            "oboe9": {"full_name": "oboe9", "start": 0, "csound_voice": 15,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "frnh1": {"full_name": "french horn1", "start": 0, "csound_voice": 16,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "frnh2": {"full_name": "french horn2", "start": 0, "csound_voice": 16,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "basn1": {"full_name": "bassoon1", "start": 0, "csound_voice": 12,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 6},
            "basn2": {"full_name": "bassoon2", "start": 0, "csound_voice": 12,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 6},
            "basn3": {"full_name": "bassoon3", "start": 0, "csound_voice": 12,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 6},
            "basn4": {"full_name": "bassoon4", "start": 0, "csound_voice": 12,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 6},
            "basn5": {"full_name": "bassoon5", "start": 0, "csound_voice": 12,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "basn6": {"full_name": "bassoon6", "start": 0, "csound_voice": 12,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 2, "max_oct": 6},
            "basn7": {"full_name": "bassoon7", "start": 0, "csound_voice": 12,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "basn8": {"full_name": "bassoon8", "start": 0, "csound_voice": 12,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 6},
            "basn9": {"full_name": "bassoon9", "start": 0, "csound_voice": 12,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 6},
            "basn10": {"full_name": "bassoon10", "start": 0, "csound_voice": 12,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 6},
            
            "vliv1": {"full_name": "violin with vib1", "start": 0, "csound_voice": 17,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},
            "vliv2": {"full_name": "violin with vib2", "start": 0, "csound_voice": 17,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},
            "vliv3": {"full_name": "violin with vib3", "start": 0, "csound_voice": 17,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},
            "vliv4": {"full_name": "violin with vib4", "start": 0, "csound_voice": 17,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},
            "vlav1": {"full_name": "viola with vib1", "start": 0, "csound_voice": 18,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 5},
            "vlav2": {"full_name": "viola with vib2", "start": 0, "csound_voice": 18,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 5},
            "celv1": {"full_name": "cello with vib1", "start": 0, "csound_voice": 19,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 5},
            "celv2": {"full_name": "cello with vib2", "start": 0, "csound_voice": 19,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 5},

            "trmp1": {"full_name": "trumpet1", "start": 0, "csound_voice": 25,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 6},
            "trmp2": {"full_name": "trumpet2", "start": 0, "csound_voice": 25,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 6},
            "trmp3": {"full_name": "trumpet3", "start": 0, "csound_voice": 25,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 6},
            "trmp4": {"full_name": "trumpet4", "start": 0, "csound_voice": 25,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 6},
            "trmb1": {"full_name": "trombone1", "start": 0, "csound_voice": 26,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 5},
            "trmb2": {"full_name": "trombone2", "start": 0, "csound_voice": 26,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 5},
            "tuba1": {"full_name": "tuba1", "start": 0, "csound_voice": 27,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 4},
            "tuba2": {"full_name": "tuba2", "start": 0, "csound_voice": 27,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 4},
            "btrp1": {"full_name": "bach trumpet1", "start": 0, "csound_voice": 39,"time_tracker_number": 0,  "volume_factor": -1, "min_oct": 2, "max_oct": 6},
            "btrp2": {"full_name": "bach trumpet2", "start": 0, "csound_voice": 39,"time_tracker_number": 0,  "volume_factor": -1, "min_oct": 2, "max_oct": 6},
            "btrp3": {"full_name": "bach trumpet3", "start": 0, "csound_voice": 39,"time_tracker_number": 0,  "volume_factor": -1, "min_oct": 2, "max_oct": 6},
            "btrp4": {"full_name": "bach trumpet4", "start": 0, "csound_voice": 39,"time_tracker_number": 0,  "volume_factor": -1, "min_oct": 2, "max_oct": 6},
            "dbas1": {"full_name": "double bass1", "start": 0, "csound_voice": 40,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 4},
            "dbas2": {"full_name": "double bass2", "start": 0, "csound_voice": 40,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 4},
            "recd1": {"full_name": "soprano recorder1", "start": 0, "csound_voice": 41,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 5, "max_oct": 7},
            "recd2": {"full_name": "soprano recorder2", "start": 0, "csound_voice": 41,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 5, "max_oct": 7},
            "alto1": {"full_name": "alto recorder1", "start": 0, "csound_voice": 42,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},
            "alto2": {"full_name": "alto recorder2", "start": 0, "csound_voice": 42,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},

            "celp3": {"full_name": "cello pizzicato3", "start": 0, "csound_voice": 4,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "celp4": {"full_name": "cello pizzicato4", "start": 0, "csound_voice": 4,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 4},
            
            "celp5": {"full_name": "cello pizzicato5", "start": 0, "csound_voice": 4,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 2, "max_oct": 4},
            "celp6": {"full_name": "cello pizzicato6", "start": 0, "csound_voice": 4,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 2, "max_oct": 4},
            "celp7": {"full_name": "cello pizzicato7", "start": 0, "csound_voice": 4,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 2, "max_oct": 4},
            "celp8": {"full_name": "cello pizzicato8", "start": 0, "csound_voice": 4,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 2, "max_oct": 4},
            
            "bgui1": {"full_name": "baritone guitar1", "start": 0, "csound_voice": 20,"time_tracker_number": 0,  "volume_factor": -3, "min_oct": 1, "max_oct": 7},
            "bgui2": {"full_name": "baritone guitar2", "start": 0, "csound_voice": 20,"time_tracker_number": 0,  "volume_factor": -3, "min_oct": 1, "max_oct": 6},
            "bgui3": {"full_name": "baritone guitar3", "start": 0, "csound_voice": 20,"time_tracker_number": 0,  "volume_factor": -3, "min_oct": 1, "max_oct": 6},
            "bgui4": {"full_name": "baritone guitar4", "start": 0, "csound_voice": 20,"time_tracker_number": 0,  "volume_factor": -3, "min_oct": 1, "max_oct": 6},
            "bgui5": {"full_name": "baritone guitar5", "start": 0, "csound_voice": 20,"time_tracker_number": 0,  "volume_factor": -3, "min_oct": 1, "max_oct": 6},
            "bgui6": {"full_name": "baritone guitar6", "start": 0, "csound_voice": 20,"time_tracker_number": 0,  "volume_factor": -3, "min_oct": 1, "max_oct": 6},
            "bgui7": {"full_name": "baritone guitar7", "start": 0, "csound_voice": 20,"time_tracker_number": 0,  "volume_factor": -3, "min_oct": 1, "max_oct": 6},
            "bgui8": {"full_name": "baritone guitar8", "start": 0, "csound_voice": 20,"time_tracker_number": 0,  "volume_factor": -3, "min_oct": 1, "max_oct": 6},
            "trmp5": {"full_name": "trumpet5", "start": 0, "csound_voice": 25,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 6},
            "frnh3": {"full_name": "french horn3", "start": 0, "csound_voice": 16,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "trian1": {"full_name": "triangle wave1", "start": 0, "csound_voice":28, "time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 7},   
            "trian2": {"full_name": "triangle wave2", "start": 0, "csound_voice":28,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "trian3": {"full_name": "triangle wave3", "start": 0, "csound_voice":28,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "trian4": {"full_name": "triangle wave4", "start": 0, "csound_voice":28,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "trian5": {"full_name": "triangle wave5", "start": 0, "csound_voice":28,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "trian6": {"full_name": "triangle wave6", "start": 0, "csound_voice":28,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "trian7": {"full_name": "triangle wave7", "start": 0, "csound_voice":28,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "trian8": {"full_name": "triangle wave8", "start": 0, "csound_voice":28,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 7},

            # ── Additional voices (pad every instrument type to at least 8) ──

            # violin pizzicato (was 4, add 4 with varied ranges)
            "vlip5": {"full_name": "violin pizzicato5", "start": 0, "csound_voice": 2,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 3, "max_oct": 7},
            "vlip6": {"full_name": "violin pizzicato6", "start": 0, "csound_voice": 2,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 3, "max_oct": 6},
            "vlip7": {"full_name": "violin pizzicato7", "start": 0, "csound_voice": 2,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 4, "max_oct": 7},
            "vlip8": {"full_name": "violin pizzicato8", "start": 0, "csound_voice": 2,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 3, "max_oct": 6},

            # viola pizzicato (was 2, add 6)
            "vlap3": {"full_name": "viola pizzicato3", "start": 0, "csound_voice": 3,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 2, "max_oct": 6},
            "vlap4": {"full_name": "viola pizzicato4", "start": 0, "csound_voice": 3,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 2, "max_oct": 5},
            "vlap5": {"full_name": "viola pizzicato5", "start": 0, "csound_voice": 3,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 3, "max_oct": 6},
            "vlap6": {"full_name": "viola pizzicato6", "start": 0, "csound_voice": 3,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 2, "max_oct": 5},
            "vlap7": {"full_name": "viola pizzicato7", "start": 0, "csound_voice": 3,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 3, "max_oct": 6},
            "vlap8": {"full_name": "viola pizzicato8", "start": 0, "csound_voice": 3,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 2, "max_oct": 6},

            # xylophone (was 1, add 7 — bright, upper register)
            "xylp2": {"full_name": "xylophone2", "start": 0, "csound_voice": 6,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 4, "max_oct": 7},
            "xylp3": {"full_name": "xylophone3", "start": 0, "csound_voice": 6,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 4, "max_oct": 7},
            "xylp4": {"full_name": "xylophone4", "start": 0, "csound_voice": 6,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},
            "xylp5": {"full_name": "xylophone5", "start": 0, "csound_voice": 6,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 4, "max_oct": 7},
            "xylp6": {"full_name": "xylophone6", "start": 0, "csound_voice": 6,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},
            "xylp7": {"full_name": "xylophone7", "start": 0, "csound_voice": 6,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 4, "max_oct": 7},
            "xylp8": {"full_name": "xylophone8", "start": 0, "csound_voice": 6,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 4, "max_oct": 7},

            # vibraphone (was 1, add 7)
            "vibp2": {"full_name": "vibraphone2", "start": 0, "csound_voice": 7,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 4, "max_oct": 7},
            "vibp3": {"full_name": "vibraphone3", "start": 0, "csound_voice": 7,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 3, "max_oct": 7},
            "vibp4": {"full_name": "vibraphone4", "start": 0, "csound_voice": 7,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 4, "max_oct": 7},
            "vibp5": {"full_name": "vibraphone5", "start": 0, "csound_voice": 7,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 3, "max_oct": 7},
            "vibp6": {"full_name": "vibraphone6", "start": 0, "csound_voice": 7,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 4, "max_oct": 7},
            "vibp7": {"full_name": "vibraphone7", "start": 0, "csound_voice": 7,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 3, "max_oct": 7},
            "vibp8": {"full_name": "vibraphone8", "start": 0, "csound_voice": 7,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 4, "max_oct": 7},

            # harp (was 1, add 7)
            "harp2": {"full_name": "harp2", "start": 0, "csound_voice": 8,"time_tracker_number": 0,  "volume_factor": 2, "min_oct": 3, "max_oct": 7},
            "harp3": {"full_name": "harp3", "start": 0, "csound_voice": 8,"time_tracker_number": 0,  "volume_factor": 2, "min_oct": 2, "max_oct": 7},
            "harp4": {"full_name": "harp4", "start": 0, "csound_voice": 8,"time_tracker_number": 0,  "volume_factor": 2, "min_oct": 3, "max_oct": 6},
            "harp5": {"full_name": "harp5", "start": 0, "csound_voice": 8,"time_tracker_number": 0,  "volume_factor": 2, "min_oct": 2, "max_oct": 7},
            "harp6": {"full_name": "harp6", "start": 0, "csound_voice": 8,"time_tracker_number": 0,  "volume_factor": 2, "min_oct": 3, "max_oct": 7},
            "harp7": {"full_name": "harp7", "start": 0, "csound_voice": 8,"time_tracker_number": 0,  "volume_factor": 2, "min_oct": 2, "max_oct": 6},
            "harp8": {"full_name": "harp8", "start": 0, "csound_voice": 8,"time_tracker_number": 0,  "volume_factor": 2, "min_oct": 3, "max_oct": 7},

            # violin martele (was 4, add 4)
            "vlim5": {"full_name": "violin martele5", "start": 0, "csound_voice": 9,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "vlim6": {"full_name": "violin martele6", "start": 0, "csound_voice": 9,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 4, "max_oct": 6},
            "vlim7": {"full_name": "violin martele7", "start": 0, "csound_voice": 9,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "vlim8": {"full_name": "violin martele8", "start": 0, "csound_voice": 9,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 5},

            # viola martele (was 2, add 6)
            "vlam3": {"full_name": "viola martele3", "start": 0, "csound_voice": 10,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},
            "vlam4": {"full_name": "viola martele4", "start": 0, "csound_voice": 10,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 5},
            "vlam5": {"full_name": "viola martele5", "start": 0, "csound_voice": 10,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},
            "vlam6": {"full_name": "viola martele6", "start": 0, "csound_voice": 10,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 5},
            "vlam7": {"full_name": "viola martele7", "start": 0, "csound_voice": 10,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},
            "vlam8": {"full_name": "viola martele8", "start": 0, "csound_voice": 10,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},

            # cello martele (was 2, add 6)
            "celm3": {"full_name": "cello martele3", "start": 0, "csound_voice": 11,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},
            "celm4": {"full_name": "cello martele4", "start": 0, "csound_voice": 11,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 5},
            "celm5": {"full_name": "cello martele5", "start": 0, "csound_voice": 11,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 4},
            "celm6": {"full_name": "cello martele6", "start": 0, "csound_voice": 11,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 5},
            "celm7": {"full_name": "cello martele7", "start": 0, "csound_voice": 11,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},
            "celm8": {"full_name": "cello martele8", "start": 0, "csound_voice": 11,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 4},


            # french horn (was 3, add 5)
            "frnh4": {"full_name": "french horn4", "start": 0, "csound_voice": 16,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "frnh5": {"full_name": "french horn5", "start": 0, "csound_voice": 16,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 2, "max_oct": 5},
            "frnh6": {"full_name": "french horn6", "start": 0, "csound_voice": 16,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 5},
            "frnh7": {"full_name": "french horn7", "start": 0, "csound_voice": 16,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 4},
            "frnh8": {"full_name": "french horn8", "start": 0, "csound_voice": 16,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 2, "max_oct": 5},

            # violin with vib (was 4, add 4)
            "vliv5": {"full_name": "violin with vib5", "start": 0, "csound_voice": 17,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},
            "vliv6": {"full_name": "violin with vib6", "start": 0, "csound_voice": 17,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 4, "max_oct": 7},
            "vliv7": {"full_name": "violin with vib7", "start": 0, "csound_voice": 17,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "vliv8": {"full_name": "violin with vib8", "start": 0, "csound_voice": 17,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 7},

            # viola with vib (was 2, add 6)
            "vlav3": {"full_name": "viola with vib3", "start": 0, "csound_voice": 18,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 5},
            "vlav4": {"full_name": "viola with vib4", "start": 0, "csound_voice": 18,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},
            "vlav5": {"full_name": "viola with vib5", "start": 0, "csound_voice": 18,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 5},
            "vlav6": {"full_name": "viola with vib6", "start": 0, "csound_voice": 18,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},
            "vlav7": {"full_name": "viola with vib7", "start": 0, "csound_voice": 18,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 5},
            "vlav8": {"full_name": "viola with vib8", "start": 0, "csound_voice": 18,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},

            # cello with vib (was 2, add 6)
            "celv3": {"full_name": "cello with vib3", "start": 0, "csound_voice": 19,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 5},
            "celv4": {"full_name": "cello with vib4", "start": 0, "csound_voice": 19,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},
            "celv5": {"full_name": "cello with vib5", "start": 0, "csound_voice": 19,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 4},
            "celv6": {"full_name": "cello with vib6", "start": 0, "csound_voice": 19,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},
            "celv7": {"full_name": "cello with vib7", "start": 0, "csound_voice": 19,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 5},
            "celv8": {"full_name": "cello with vib8", "start": 0, "csound_voice": 19,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 4},

            # trumpet (was 5, add 3)
            "trmp6": {"full_name": "trumpet6", "start": 0, "csound_voice": 25,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 6},
            "trmp7": {"full_name": "trumpet7", "start": 0, "csound_voice": 25,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 3, "max_oct": 6},
            "trmp8": {"full_name": "trumpet8", "start": 0, "csound_voice": 25,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},

            # trombone (was 2, add 6)
            "trmb3": {"full_name": "trombone3", "start": 0, "csound_voice": 26,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 5},
            "trmb4": {"full_name": "trombone4", "start": 0, "csound_voice": 26,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 4},
            "trmb5": {"full_name": "trombone5", "start": 0, "csound_voice": 26,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},
            "trmb6": {"full_name": "trombone6", "start": 0, "csound_voice": 26,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 5},
            "trmb7": {"full_name": "trombone7", "start": 0, "csound_voice": 26,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 1, "max_oct": 4},
            "trmb8": {"full_name": "trombone8", "start": 0, "csound_voice": 26,"time_tracker_number": 0,  "volume_factor": 0, "min_oct": 2, "max_oct": 5},

            # tuba (was 2, add 6)
            "tuba3": {"full_name": "tuba3", "start": 0, "csound_voice": 27,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 4},
            "tuba4": {"full_name": "tuba4", "start": 0, "csound_voice": 27,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 3},
            "tuba5": {"full_name": "tuba5", "start": 0, "csound_voice": 27,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 4},
            "tuba6": {"full_name": "tuba6", "start": 0, "csound_voice": 27,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 3},
            "tuba7": {"full_name": "tuba7", "start": 0, "csound_voice": 27,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 4},
            "tuba8": {"full_name": "tuba8", "start": 0, "csound_voice": 27,"time_tracker_number": 0,  "volume_factor": 1, "min_oct": 1, "max_oct": 4},
            
            # bosendorfer piano (64 polyphonic slots for piano mode / ball11.csd)
            "bosen01": {"full_name": "bosendorfer piano 01", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen02": {"full_name": "bosendorfer piano 02", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen03": {"full_name": "bosendorfer piano 03", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen04": {"full_name": "bosendorfer piano 04", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen05": {"full_name": "bosendorfer piano 05", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen06": {"full_name": "bosendorfer piano 06", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen07": {"full_name": "bosendorfer piano 07", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen08": {"full_name": "bosendorfer piano 08", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen09": {"full_name": "bosendorfer piano 09", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen10": {"full_name": "bosendorfer piano 10", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen11": {"full_name": "bosendorfer piano 11", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen12": {"full_name": "bosendorfer piano 12", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen13": {"full_name": "bosendorfer piano 13", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen14": {"full_name": "bosendorfer piano 14", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen15": {"full_name": "bosendorfer piano 15", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen16": {"full_name": "bosendorfer piano 16", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen17": {"full_name": "bosendorfer piano 17", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen18": {"full_name": "bosendorfer piano 18", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen19": {"full_name": "bosendorfer piano 19", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen20": {"full_name": "bosendorfer piano 20", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen21": {"full_name": "bosendorfer piano 21", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen22": {"full_name": "bosendorfer piano 22", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen23": {"full_name": "bosendorfer piano 23", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen24": {"full_name": "bosendorfer piano 24", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen25": {"full_name": "bosendorfer piano 25", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen26": {"full_name": "bosendorfer piano 26", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen27": {"full_name": "bosendorfer piano 27", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen28": {"full_name": "bosendorfer piano 28", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen29": {"full_name": "bosendorfer piano 29", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen30": {"full_name": "bosendorfer piano 30", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen31": {"full_name": "bosendorfer piano 31", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen32": {"full_name": "bosendorfer piano 32", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen33": {"full_name": "bosendorfer piano 33", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen34": {"full_name": "bosendorfer piano 34", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen35": {"full_name": "bosendorfer piano 35", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen36": {"full_name": "bosendorfer piano 36", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen37": {"full_name": "bosendorfer piano 37", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen38": {"full_name": "bosendorfer piano 38", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen39": {"full_name": "bosendorfer piano 39", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen40": {"full_name": "bosendorfer piano 40", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen41": {"full_name": "bosendorfer piano 41", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen42": {"full_name": "bosendorfer piano 42", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen43": {"full_name": "bosendorfer piano 43", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen44": {"full_name": "bosendorfer piano 44", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen45": {"full_name": "bosendorfer piano 45", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen46": {"full_name": "bosendorfer piano 46", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen47": {"full_name": "bosendorfer piano 47", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen48": {"full_name": "bosendorfer piano 48", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen49": {"full_name": "bosendorfer piano 49", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen50": {"full_name": "bosendorfer piano 50", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen51": {"full_name": "bosendorfer piano 51", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen52": {"full_name": "bosendorfer piano 52", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen53": {"full_name": "bosendorfer piano 53", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen54": {"full_name": "bosendorfer piano 54", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen55": {"full_name": "bosendorfer piano 55", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen56": {"full_name": "bosendorfer piano 56", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen57": {"full_name": "bosendorfer piano 57", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen58": {"full_name": "bosendorfer piano 58", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen59": {"full_name": "bosendorfer piano 59", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen60": {"full_name": "bosendorfer piano 60", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen61": {"full_name": "bosendorfer piano 61", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen62": {"full_name": "bosendorfer piano 62", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen63": {"full_name": "bosendorfer piano 63", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            "bosen64": {"full_name": "bosendorfer piano 64", "start": 0, "csound_voice": 29, "time_tracker_number": 0, "volume_factor": 1, "min_oct": 1, "max_oct": 7},
            }
    for inx, voice in zip(count(0,1), voice_time):
            # logging.info(voice)
        voice_time[voice]["time_tracker_number"] = inx
    return (voice_time)


def find_root_mode(midi_file_name):
    """Analyze a MIDI file to determine its root note and mode (major/minor)."""
    keys = set_accidentals(False) # this use of keys is to search through the letters. It requires only the naturals and sharps
    # logging.debug(f'determining root & mode for: {file_name = }')
    s = m21.converter.parse(midi_file_name)
    fis = str(s.analyze('key'))
    # logging.debug(f'music21 says: {fis = }')
    key_name, mode = fis.split()
    # logging.debug(f'after split. {key_name = }, {mode = }')
    i = 0
    root = 9999
    for key in keys:
          letter_only = key[0]
          # logging.debug(f'{letter_only = }, {key_name = }')
          if letter_only.upper() == key_name.upper():
                root = i
                # logging.debug(f'found a match between music21 {letter_only = }, and {key = } as {root = }, {mode = }')
                break
          i += 1
    if root == 9999: return (9999)
    return (root, mode, s)

def load_from_midi_file(file_name, quantization = 4):
    """Load a MIDI file and convert it to a chorale array with timing information."""
    logging.debug(f'{file_name = }, {quantization = }')
    mid = mido.MidiFile(file_name, clip = True)
    logging.debug(f'{mid.length = }') # total playback time in seconds 24.5
    measures = int(mid.length)
    ticks_per_beat = mid.ticks_per_beat
    slots_per_quarter = ticks_per_beat // quantization
    logging.debug(f'{ticks_per_beat = }, {slots_per_quarter = }, {ticks_per_beat // slots_per_quarter * quantization * 12 = }')
    logging.debug(f'{mid.length = }')
    chorale = np.zeros((4, ticks_per_beat // slots_per_quarter * quantization * measures), dtype = int)
    logging.debug(f'{chorale.shape = },')
    mido_keys = [['A', 'A#m', 'Ab', 'Abm', 'Am', 'B', 'Bb', 'Bbm', 'Bm', 'C', 'C#', 'C#m', 'Cb', 'Cm', 'D', 'D#m', 'Db',\
            'Dm', 'E', 'Eb', 'Ebm', 'Em', 'F', 'F#', 'F#m', 'Fm', 'G', 'G#m', 'Gb', 'Gm'],
        [9, 10, 8, 8, 9, 11, 10, 10, 11, 0, 1, 1, 11, 0, 2, 3, 1, 2, 4, 3, 3, 4, 5, 6, 6, 5, 7, 8, 6, 7],
            ['maj', 'min', 'maj', 'min', 'min', 'maj', 'maj', 'min', 'min', 'maj', 'maj', 'min', 'maj', 'min', 'maj', 'min', 'maj',\
            'min', 'maj', 'maj', 'min', 'min', 'maj', 'maj', 'min', 'min', 'maj', 'min', 'maj', 'min']]
    for track_num, track in enumerate(mid.tracks):
        chorale_num = 0
        voice = track_num - 1
        for msg_num, msg in zip(count(0,1), track):
                if msg.is_meta:
                    if msg.type == 'key_signature':
                            root = msg.key
                            logging.debug(f'{msg_num = }, {track_num = }: {root = }')
                    elif msg.type == 'time_signature':
                            time_sig_num = msg.numerator
                            time_sig_den = msg.denominator
                            time_sig_clocks = msg.clocks_per_click
                            ticks_32_per_beat = msg.notated_32nd_notes_per_beat
                            logging.debug(f'{msg_num = }, {track_num = }: {time_sig_num = }, {time_sig_den = }, {time_sig_clocks = }, {ticks_32_per_beat = }')
                    elif msg.type == 'set_tempo':
                            tempo = msg.tempo
                            logging.debug(f'{msg_num = }, {track_num = }: {tempo = }')
                    elif msg.type == 'end_of_track': pass
                            # end_of_track = msg.time
                            # logging.info(f'{msg_num = }, {track_num = }: {end_of_track = }')
                else: # not meta
                    if msg.type == 'note_on': pass
                    elif msg.type == 'note_off':
                            slots = msg.time // slots_per_quarter
                            logging.debug(f'note off: {voice = }, {msg.time = }, note info: {msg.note}, {msg.note // 12}, {slots = }, {chorale_num = }')
                            chorale[voice, chorale_num:chorale_num + slots] = msg.note
                            # logging.info(f'chorale[{voice}, {chorale_num}:{chorale_num + slots}], {chorale[voice, chorale_num:chorale_num + slots] = }')
                            chorale_num += slots
                    elif msg.type == 'pitchwheel': pass
                    elif msg.type == 'program_change': pass
                    else: logging.info(f'{msg_num = }, {voice = }: {msg = }')
    chorale = chorale[:voice + 1, :chorale_num]
    
    time_sig = str(time_sig_num) + '/' + str(time_sig_den)
    
    for root_num in np.arange(len(mido_keys[0])):
        if mido_keys[0][root_num] == root:
                break
    root_note = mido_keys[1][root_num]
    mode = mido_keys[2][root_num]
    if mode == 'min': mode = 'minor'
    elif mode == 'maj': mode = 'major'
    logging.debug(f'{root = }, {mode = }, {chorale_num = }, {quantization = }, {slots_per_quarter = }')
    return chorale, root_note, mode, time_sig 

def read_from_midi(midi_file_name, quantizer = 4):
    """Read a MIDI file and convert it to a chorale array using muspy."""
    root, mode, s = find_root_mode(midi_file_name)
    # logging.info(f'{len(s) = }')
    music = muspy.from_music21(s, resolution=24) # convert the music21 object to a muspy object
    # logging.info(f'{len(music) = }')
    sample, root, mode, pit_cl_ent, pcu = muspy_to_sample_root_mode(music, quantizer = quantizer)  
    return sample.T, root, mode, s, pit_cl_ent, pcu

def midi_to_music21(midi_file_name, chorale_number):
    """Load a chorale from a numpy file and get its key information from a MIDI file."""
    root, mode, s = find_root_mode(midi_file_name)
    logging.debug(f'just back from find_root_mode. {root = }')
    # mid = MidiFile(os.path.join(midi_file_name))
    numpy_file = 'chorale' + str(chorale_number) + '.npy'
    chorale = np.load(numpy_file)
    # chorale = np.concatenate((chorale, np.zeros((4,1),dtype=int)),axis = 1) # add a bit at the end so you don't loose the ending
    logging.debug(f'{chorale_number = }, {root = }, {mode = }, {chorale.shape = }')
    return chorale, root, mode, s

# this is passed a muspy music object - optimize quantizer
def muspy_to_sample_root_mode(music, quantizer = 4):
    """Convert a muspy music object to a sample array with root and mode information."""
    if music.key_signatures != []: # check if the midi file includes a *key signature* - some don't
        root = music.key_signatures[0].root 
        mode = music.key_signatures[0].mode # major or minor
    else: 
        logging.debug('Warning: no key signature found. Assuming C major')
        mode = "major"
        root = 0    
    if music.time_signatures != []: # check if the midi file includes a *time signature* - some don't
        numerator = music.time_signatures[0].numerator
        denominator = music.time_signatures[0].denominator 
    else: 
        logging.debug('Warning: no time signature found. Assuming 4/4')
        numerator = 4
        denominator = 4
    # turn it into a piano roll
    piano_roll = muspy.to_pianoroll_representation(music, encode_velocity=False)
    q = music.resolution # quarter note value in this midi file. Default resolution is 24. 
#     beats = music.beats # list of beat times in seconds
    # This means each quarter note consumes 24 time slots. 1/8th note is 12, 1/16th note is 6. 
    # This implies that I could pick up every 6th note and get everything I need. Or compress the result by 6x. 
    q16 = q  // quantizer # 24 / 4 = 6 which equates to catching every 1/16th note. In some cases this is too little, or too much. I'll have to figure out how to determine this more systematically. I just created a dictionary that has the right quantizer value for each chorale. This will cause trouble later. 
    logging.debug(f'time signatures: {numerator}/{denominator}')
    time_steps = int(np.ceil(piano_roll.shape[0] / q16)) # the higher of the number of voices or q16
    logging.debug(f'music.resolution: {q = }. {q16 = }, {time_steps = } 1/16th notes. {piano_roll.shape = }') # q = 24
    # piano_roll.shape = (1537, 128) # 1537 time steps, midi notes from 0 - 127
    pit_cl_ent = muspy.pitch_class_entropy(music) # determine the pitch class entropy of the chorale
    pcu = muspy.n_pitch_classes_used(music)    # how many pitches were used out of the 12 possible
    # This loop is able to load an array of shape N,4 with the notes that are being played in each time step
    sample = np.zeros(shape=(time_steps, 4), dtype = int) # typical chorale has 257 time_steps. Lasso has more.   
    notes_in_chord = 0
    for click in np.arange(0, piano_roll.shape[0], q16): # send every 6th note in the piano roll to be processed
        time_interval = click // q16
        voice = 3 # assign the first to the low voices and decrement voice for the higher voices
        for inx in np.arange(piano_roll.shape[1]): #  check if any notes are non-zero, that will be the one-hot item
            note_in_chord = 0
            if (piano_roll[click][inx]): # if velocity anything but zero - unless you set encode_velocity = False
                  sample[time_interval][voice] = inx 
                  notes_in_chord += 1
                  voice -= 1 # next instrument will get the higher note. 
            if notes_in_chord < 4: logging.debug(f'{click = }, {inx = }, {notes_in_chord = }')
    logging.debug(f'{sample.shape = }') # (257, 4)
    while np.sum(sample[-1:] == 0): # if the last note is all zeros, remove it.
          sample = sample[0:-1,:]
          logging.debug(f'{sample.shape = }') # (256, 4)
    if np.sum(sample[-1:] == 0): # this should never execute
          sample = sample[0:-1,:]
          logging.debug(f'{sample.shape = }') # (256, 4)
    
    return (sample, root, mode, pit_cl_ent, pcu)     

def read_from_corpus(work, quantizer = 4):
    """Read a chorale from the music21 corpus and convert it to a chorale array."""
    s = parse_score(work) # Scores/ or the music21 corpus (MusicXML first). For example Herzliebster is 'bwv244.3'
    # then immediately convert it to a muspy object. 
    
    muspy_object = muspy.from_music21(s)
    logging.debug(f'{muspy_object = }')
    sample, root, mode, pit_cl_ent, pcu = muspy_to_sample_root_mode(muspy_object, quantizer = quantizer)
    logging.debug(f'{sample.shape = }, {root = }, {mode = }, {round(pit_cl_ent,2) = }, {pcu = }')
    chorale = sample.T
    logging.debug(f'{chorale.shape = }')
    return chorale, root, mode, s


def read_from_numpy(chorale_number):
    """Load a chorale from a numpy file using a MIDI file for metadata."""
    file_name = 'sample' + str(chorale_number) + '.mid' # pull from the set of synthetic chorales
    chorale, root, mode, s = midi_to_music21(file_name, chorale_number)
    return chorale, root, mode, s

# This function goes through the array of cents, octaves and builds a list of slides to deal with cent values that have the same midi note but different cent values.
# In other words, if the composer did not intend to have a new note at the point where the cent value changes, I will alter the chorale_in_cents array as follows:
# 1.    If two notes in a voice have the same 12 TET value, this indicates the composer intend them to be played as one note.
# 2.    If my tuning algorithm made them two different cent values, then this function will make them one note, but with a slide from the first cent value to the next.
# 3.    Downstream functions treat notes with any change in cent value, octave, or glide as a single note. 
#     All with the same values will sound as a single note
# this function should be called once for each chorale processed. 
def build_glides_array(chorale_in_cents_slides, keys, max_cents_slide=45):
    """
    Build an array of glides/slides for notes with same MIDI value but different cent values.

    When two consecutive notes in a voice have the same 12-TET value but different cent
    values, this function creates a glide between them rather than treating them as separate
    notes. The chorale_in_cents_slides array is modified in place to set all cent values
    in a glide region to the initial value, and a glide function table number is assigned.
    """
    logging.debug(f'In build_glides_array. {chorale_in_cents_slides.shape = }, {chorale_in_cents_slides.shape[0:2] = }') # , {chorale_in_cents[:,:].shape = }
    t_num = 5000 # first ftable dedicated to slides; keep above sample-table range
    glides = np.zeros(chorale_in_cents_slides.shape[0:2], dtype = int)
    logging.debug(f'{glides.shape = }')
    stored_fn = np.zeros(9, dtype = float)
    stored_gliss = dmu.init_stored_gliss(starting_location = t_num, values_in_ftable = stored_fn.shape[0]) # initialize the stored_gliss array 
    logging.info(f'{stored_gliss.shape = }')
    
    prev_chord_12 = np.zeros((4,), dtype = int)
    prev_chord_cents = np.zeros((4,), dtype = int)
    max_delta_cents = 0
    min_delta_cents = 0 
    # 12/10/23 changed logging.debug to logging.debug to surface the glides/slides

    for chord_num in np.arange(chorale_in_cents_slides.shape[1]): # some number of chords in every chorale.
        modified_chord = False
        chord_cents = chorale_in_cents_slides[:,chord_num,0] # this is the cent value
        octave = chorale_in_cents_slides[:,chord_num,1] # this is the octave value
        chord_12 = np.array([int(round(note / 100, 0) % 12) for note in chord_cents]) # original midi number
        note_names = np.array([keys[note] for note in chord_12])
        logging.debug(f'chord# {chord_num}, {chord_cents = }, {chord_12 = }, {note_names = }, {octave = }')
        for note_num, note_cents, note_12, prev_note_cents, prev_12 in zip(count(0), chord_cents, chord_12, prev_chord_cents, prev_chord_12):
            if note_12 == prev_12: # if the two notes have the same 12TET note value, then inspect their cent values for differences between adjacent time steps
                if note_cents > 1150: note_cents = note_cents - 1200
                if prev_note_cents > 1150: 
                     temp_prev_note_cents = prev_note_cents - 1200 # how does this affect downstream processing?
                else: temp_prev_note_cents = prev_note_cents
                delta_cents = note_cents - temp_prev_note_cents # calculate the cent value difference # 
            #     if abs(delta_cents) > 1: 
                logging.debug(f'checking slide size. {note_cents = }, {temp_prev_note_cents = }, {abs(delta_cents) = }')
                if 1 < abs(delta_cents) < max_cents_slide: # if it's more than 1 (should this be a larger slop value?) and less than max_cents_slide make the slide
                    modified_chord = True
                    logging.debug(f'starting the slide. voice_num = {note_num}, {note_cents = }, {prev_note_cents = }, {temp_prev_note_cents = }, {delta_cents = }')
                    max_delta_cents = np.max([max_delta_cents, delta_cents])
                    min_delta_cents = np.min([min_delta_cents, delta_cents])
                    logging.debug(f'{min_delta_cents = }, {max_delta_cents = }, {delta_cents = }')
                    logging.debug(f'same 12 TET note, {delta_cents = }, chord# {chord_num}, voice# {note_num}, {keys[prev_12]}, {temp_prev_note_cents = }, {note_cents = }')
                    
                    prev_chord_num = chord_num - 1 # set the lookback index to one prior to the current chord number 
                    while prev_note_cents == chorale_in_cents_slides[note_num, prev_chord_num,0] and prev_chord_num >= 0: # if the cent value is the same, keep going back
                        logging.debug(f'{prev_chord_num = }, chorale_in_cents_slides[{note_num}, {prev_chord_num}, 0]: {chorale_in_cents_slides[note_num,prev_chord_num, 0]}')
                        prev_chord_num -= 1
                    first_chord_num = prev_chord_num + 1 # store the first cent value equal to the one at the change
                    logging.debug(f'found first instance of {prev_note_cents = } at voice {note_num} in chord# {first_chord_num}')
                    next_chord_num = chord_num # start searching for all the time slots that have the second cent value 
                    # while note_cents == chorale_in_cents_slides[note_num, next_chord_num, 0] and next_chord_num < chorale_in_cents_slides.shape[1] - 1: 
                    while next_chord_num < chorale_in_cents_slides.shape[1] and note_cents == chorale_in_cents_slides[note_num, next_chord_num, 0]:
                        logging.debug(f'{next_chord_num = }, chorale_in_cents_slides[{note_num}, {next_chord_num}, 0]{chorale_in_cents_slides[note_num,next_chord_num, 0]}')
                        next_chord_num += 1
                    if next_chord_num == chorale_in_cents_slides.shape[1]: # if you are at the end of the array
                        next_chord_num += 1
                    last_chord_num = next_chord_num # store last one in the set equal to the one after the change
                    logging.debug(f'found last instance of {note_cents = } at voice# {note_num} in chord# {last_chord_num - 1}')
                    slide_array = chorale_in_cents_slides[note_num, first_chord_num:last_chord_num, 0] # a list of cents, some at the initial value, others at the target value
                    u, ind = np.unique(slide_array, return_index=True)
                    slide_unique_order_preserved = u[np.argsort(ind)]
                    logging.debug(f'need a slide from chord: {first_chord_num} to chord {last_chord_num} {slide_array = }, {slide_array.shape = }, {slide_unique_order_preserved = }')
                    ratio = round(np.power(2, delta_cents/1200), 6) # how large to make the slide, convert the cents to a decimal ratio. 6 decimal places is probably too many
                    logging.debug(f'{delta_cents = }, {ratio = }')
                    chorale_in_cents_slides[note_num, first_chord_num:last_chord_num, 0] = prev_note_cents # set the cents in all the identified time slots to the initial cent value 
                    logging.debug(f'about to fix the octaves across the slide. {chorale_in_cents_slides[note_num, first_chord_num:last_chord_num, 1] = }, {prev_note_cents = }')
                    if prev_note_cents > 1150: 
                        chorale_in_cents_slides[note_num, first_chord_num:last_chord_num, 1] = chorale_in_cents_slides[note_num, first_chord_num, 1]
                        logging.debug(f'after the fix octaves across the slide. {chorale_in_cents_slides[note_num, first_chord_num:last_chord_num, 1] = }')
                    logging.debug(f'chorale_in_cents_slides[{note_num}, {first_chord_num}:{last_chord_num}: {chorale_in_cents_slides[note_num, first_chord_num:last_chord_num, 0]}')
                    # smoothest array is this: f1504.0 0 256.0 -6 1 128 0.9860465 128 0.972093  
                    fn_array = np.array([t_num, 0, 256, -6, 1, 128, np.average((1, ratio)), 128, ratio]) # 'cubic64_64_128' segments of cubic polynomials,
                    logging.debug(f'{[round(item,3) for item in fn_array[[0,8]]] = }, {fn_array.shape = }')
                    # look in the table of gliss ftables for one that nearly exactly matches the one required here. Strip off the 0th element, that's the table number
                    found = False
                    if stored_gliss.shape[0] > 0:
                        for look_for_fn in stored_gliss:
                            # if this ftable array is in the stored_gliss array, then use it.
                            if np.allclose(fn_array[1:], look_for_fn[1:], rtol = 1e-4): # relative tolerance level is small: 0.0001
                                found = True
                                logging.debug(f'{found = }. Already stored this fn_array: {[round(item,3) for item in fn_array[[0,8]]] = } as ftable {look_for_fn[0] = }') 
                                logging.debug(f'assigning {look_for_fn[0]} ftable to glides[{note_num}, {first_chord_num}:{last_chord_num}]')
                                glides[note_num, first_chord_num:last_chord_num] = look_for_fn[0] # store the existing fn number in all the chords that need it
                    logging.debug(f'{found = }, {stored_gliss.shape = }')
                    if not found: # if you didn't find the array in the stored_gliss array, then store it there 
                        logging.debug(f'did not find the array in {stored_gliss.shape = }. store this array as glide {t_num} at glides[{note_num}, {first_chord_num}:{last_chord_num}]')
                        logging.debug(f'assigning {t_num} ftable to glides[{note_num}, {first_chord_num}:{last_chord_num}]')
                        glides[note_num, first_chord_num:last_chord_num] = t_num
                        stored_gliss = np.vstack((stored_gliss, fn_array))
                        logging.debug(f'In newly found, after vstack. {[round(item,3) for item in fn_array[[0,8]]] = }, {t_num = }, {stored_gliss.shape = }')
                        t_num += 1
        prev_chord_cents = chord_cents
        prev_chord_12 = chord_12   
        if modified_chord: logging.debug(f'chord# {chord_num}, {chord_cents = }, {chord_12 = }, {note_names = }, {octave = }')
    logging.info(f'{min_delta_cents = }, {max_delta_cents = }')
    logging.info(f'end of build_glides_array. {chorale_in_cents_slides.shape = }, {glides.shape = }, {stored_gliss.shape = }, {t_num = }')
    return chorale_in_cents_slides, glides, stored_gliss, t_num  


def mismatch_check(chorale_in_cents, chorale):
    """Check if pitch classes derived from cent values match original MIDI pitch classes."""
    logging.debug(f'In mismatch_check. {chorale_in_cents.shape = }, {chorale.shape = }')
    mismatch = False
    prev_chord = np.zeros(chorale.shape[0], dtype=int)
    for chord_num, chord_in_cents, chord_in_midi in zip(count(0,1), chorale_in_cents.T, chorale.T):
        if not np.array_equal(prev_chord, chord_in_midi):
                final_12 = np.array([int(round(note / 100,0) % 12) for note in chord_in_cents])
                original_12 = np.array([note % 12 for note in chord_in_midi])
                logging.debug(f'in mismatch_check in adaptive_tuing_util {chord_num= }, {final_12 = }, {original_12 = }')
                # Any voicing of the right notes passes.  Sorting asks that without
                # enumerating permutations, which is hopeless beyond about ten voices.
                if not np.array_equal(np.sort(final_12), np.sort(original_12)):
                    logging.debug(f'mismatch between the original MIDI notes {chord_num = }, {original_12 = }, {final_12 =  }')
                    logging.info(f'mismatch between the original MIDI notes {chord_num = }, {original_12  = }, {final_12 =  }')
                    logging.info(f'Original scale degrees: {original_12 % 12 = }\nScale degrees derived from the cent values: {final_12 = }')
                    logging.info(f'{original_12 % 12 = }')
                    mismatch = True
        prev_chord = np.copy(chord_in_midi)
    return mismatch

def _find_limit(ratio_string, penalize_7_11=False, multiply=False):
    """Calculate a limit value for a ratio string (e.g., "3/2" or "1")."""
    if len(ratio_string) == 1: # Fraction returns a '1' for the ratio 1/1. All other Fraction ops return a ratio
        den_str = ratio_string
        num_str = '1'
    else:
        num_str, den_str = ratio_string.split('/')
    
    num = int(num_str)
    den = int(den_str)
    
    if multiply:
        max_num_den = num * den
    else:
        max_num_den = num + den

    if penalize_7_11: # penalize these prime numbers greater than 7 and less than 31: 11, 13, 17, 19, 23, 29
        primes_to_penalize = {'11', '13', '17', '19', '23', '29'}
        if any(p in ratio_string for p in primes_to_penalize):
                max_num_den *= 3
    return max_num_den  

# this builds an array of ratio, cents, num_dem for each ratio in the tonality diamond. If penalize_7_11, then double the value of num_dem
def build_tonal_diamond(limit_value, limit_denominator=50, penalize_7_11=False, multiply=False):
    """
    Build a tonal diamond array with ratios, cent values, and limit scores.

    Creates an array of all ratios in the tonality diamond up to the specified limit,
    converts them to cents, and calculates limit scores (sum or product of numerator
    and denominator).
    """
    tonal_diamond_ratios = np.array(dmu.build_all_ratios(limit_value = limit_value)) # assemble an array floating point ratios to the 31 limit # limit_value = limit_value
    tonal_diamond_ratios = np.append(tonal_diamond_ratios, [2.0], axis=0) # add 2:1 to the end of the array to make 257.
    tonal_diamond_ratios = np.unique(tonal_diamond_ratios, axis = 0) # reduce from 256 to a sorted list of 214 values
    # ratio, cents, num_dem
    # you now have a list of all the ratios in the tonality diamond to the 31 limit 
    # convert the ratios to cents. 
    tonal_diamond_cents = np.array([int(round(dmu.ratio_to_cents(just_ratio),0)) for just_ratio in tonal_diamond_ratios])
    # You now have a list of cent values that are within the tonality diamond to the 31 limit
    # assemble a list of numerators and denominators for all of the values in the ratio and cent arrays
    tonal_diamond_num_den = np.array([_find_limit(str(Fraction(just_ratio).limit_denominator(limit_denominator)), penalize_7_11=penalize_7_11, multiply=multiply) for just_ratio in tonal_diamond_ratios])

                
    # this array will enable you to score based on the numerators and denominators of the ratios to the 31 limit
    # Each array has 214 values, assuming limit_value = 31. 66 for limit_max=17
    tonal_diamond_values = np.array([(ratio, cents, num_dem) for ratio, cents, num_dem in zip(tonal_diamond_ratios, tonal_diamond_cents, tonal_diamond_num_den)])
    logging.debug(f'{[var.shape for var in [tonal_diamond_ratios, tonal_diamond_cents, tonal_diamond_num_den, tonal_diamond_values]]}') 
    # for limit_value = 31: this results in [(214,), (214,), (214, 3)]
    # from now on, the arrays are sorted, so you can use np.searchsorted to find where the desired value would go if it existed. 
    logging.info(f'{limit_value = }, {limit_denominator = }, {tonal_diamond_values.shape = }')
    return tonal_diamond_values

stringify = lambda x: '1/1' if x == 1 else str(Fraction(x).limit_denominator(50))

# when provided with a 4 note chord in midi_numbers (0-127) this function returns the steps in cents (1200 EDO)
# I assign values based on the 12TET cent values. 
def note_to_1200_edo(midi_numbers, original_12 = np.arange(0, 1200, 100)):
    """Convert MIDI note numbers to 1200-EDO cent values."""
    # Convert a midi_number value of zero to -1. 0 indicates no number in this midi time_step format.
    if np.sum(midi_numbers) == 0: # watch out for a chord of all zeros. That's not right.
        logging.debug(f'{midi_numbers = }')
        return np.zeros(len(midi_numbers), dtype = int)
    # convert all the midi_numbers to steps in cents unless 0
    ifzero = lambda num: -1 if num == 0 else original_12[num % 12] # do I still need this? Yes because otherwise you end up with zeros in notes.
    step_in_1200_edo = np.array([ifzero(note) for note in midi_numbers]) # execute the lambda function in a list comprehension
    # at this point you have converted the notes with zero values to another note value in the chord, so it won't influence the interval calculations.
    return step_in_1200_edo

def limit_format(values):
    """Format tonal diamond values as (ratio_string, cents, limit_score)."""
    # this function expects three values, and can't handle fewer. 
    ratio = values[0]
    cents = values[1]
    num_dem = values[2]
    return stringify(ratio), int(round(cents)), int(num_dem)

# generate a sequence of 0, -1, 1, -2, 2, -3, 3 up to the max_value
def sequence_generator(max_value):
    """Generate a sequence of integers: 0, -1, 1, -2, 2, ..., -max_value, max_value."""
    paired_values = max_value 
    yield 0
    for n in range(1, paired_values + 1):
          yield -n
          yield n

# The goal of this function is to find the optimal index into the tonal diamond based on these criteria:
# If you find an interval distance that matches a cent value in the tonal_diamond (ratio, cents, sum(num + den)) or 
# the one that is just below the value of the distance if the distance value were to be inserted. 
# Then, starting at that position search up and down alternatively through the tonal_diamond based on the value of tolerance
# for ratios whose cents value is closest to the distance value. The one that matches distance is considered qualified. 
# It stores the cost of the ratio (sum(num,den)) as min_score and continues to search within the tolerance looking
# for one that has a lower score. The one with the lowest score is returned as min_loc. It's the starting point for 
# the collection of intervals to consider for the target distance. 
# If none exactly match the distance, the ratio slightly smaller than distance is returned. 
def best_ratio_index(distance, tolerance, tonal_diamond):
    """
    Find the optimal index into the tonal diamond for a given interval distance.

    Searches within tolerance range for ratios matching the distance, preferring
    those with lower limit scores (more consonant intervals).
    """
    dbg = _debugging()
    if dbg: logging.debug(f'{distance = }, {tolerance = }, {tonal_diamond.shape = }')
    min_score = 9999
    min_loc = 9999
    distance = np.abs(distance)
    for gap in sequence_generator(tolerance):
        index_to_limits = np.min([np.searchsorted(tonal_diamond[:, 1], distance + gap), tonal_diamond.shape[0] - 1])
        if dbg: logging.debug(f'in best_ratio_index. {index_to_limits = }, {distance + gap = }, {tonal_diamond[index_to_limits, 1] = }')
        if tonal_diamond[index_to_limits, 1] == distance + gap:  
                if tonal_diamond[index_to_limits, 2] < min_score:
                    min_score = tonal_diamond[index_to_limits, 2]
                    min_loc = index_to_limits
    if min_loc == 9999: min_loc = index_to_limits # if the tolerance is not sufficient to find a ratio at all
    
    if dbg: logging.debug(f'{min_loc = }, {min_score = }, {distance = }, {tolerance = }, {tonal_diamond.shape = }')
    return min_loc


# the hotter the temperature (closer to 1.0) the more likely it will choose values that are less optimal. As it cools, it is more likely to choose the optimum. 
def annealing(temperature, range = 7):
    """
    Calculate annealing range based on temperature.

    Higher temperature (closer to 1.0) allows exploration of less optimal values.
    Lower temperature favors optimal choices.
    """
    return int(np.round(range * temperature,0))



# # This routine rearranges the notes in the chord so that they match the original midi note order. It can accept either pitch class or midi value.
def rearrange_notes(chord_in_cents, midi_notes):
    """
    Rearrange chord notes to match the original MIDI note order.

    For each target pitch class from midi_notes, finds the tuned cent value
    in chord_in_cents with the matching pitch class. Uses direct matching
    instead of permutation enumeration, so it scales to any chord size.
    """
    original_midi_12 = midi_notes % 12
    tuned_12 = np.array([int(round(note / 100, 0) % 12) for note in chord_in_cents])
    final_result = np.zeros_like(chord_in_cents)
    matched = np.zeros(len(chord_in_cents), dtype=bool)
    used = np.zeros(len(chord_in_cents), dtype=bool)
    for i, target_pc in enumerate(original_midi_12):
        for j, tuned_pc in enumerate(tuned_12):
            if not used[j] and tuned_pc == target_pc:
                final_result[i] = chord_in_cents[j]
                used[j] = True
                matched[i] = True
                break
    # Fill any unmatched positions with remaining unused tuned values
    if not matched.all():
        unused_indices = np.where(~used)[0]
        unmatched_indices = np.where(~matched)[0]
        for k, idx in enumerate(unmatched_indices):
            if k < len(unused_indices):
                final_result[idx] = chord_in_cents[unused_indices[k]]
    final_12 = np.array([int(round(note / 100, 0) % 12) for note in final_result])
    return final_result, final_12

# cent and pitch-class helpers, originally written by Edge Copilot, modified by me
def cent_distance_mod_1200(a, b):
    """
    Minimal absolute distance in cents between two pitches a and b,
    measured on a 1200-cent circle (one octave).
    """
    diff = abs(a - b) % 1200
    return min(diff, 1200 - diff)

def signed_delta_mod_1200(current, target):
    """
    Minimal signed shift (in cents) to move `current` to `target` on the 1200-cent circle.
    Range: (-600, 600].
    """
    d = (target - current) % 1200
    if d > 600:
        d -= 1200
    return d

def circular_span(values, octave=1200):
    """
    Minimum arc on a circle of circumference `octave` that covers all values.

    Handles the octave-boundary artifact (e.g. C♮ values near 0 and 1200
    that are musically close but numerically distant).
    """
    if len(values) < 2:
        v = values[0] if values else 0.0
        return 0.0, v, v
    sv = sorted(values)
    n = len(sv)
    # Gaps between consecutive sorted values, plus the wrap-around gap
    gaps = [sv[i + 1] - sv[i] for i in range(n - 1)]
    gaps.append(octave - sv[-1] + sv[0])
    max_gap_idx = max(range(n), key=lambda i: gaps[i])
    span = octave - gaps[max_gap_idx]
    lo = sv[(max_gap_idx + 1) % n]
    hi = sv[max_gap_idx]
    return span, lo, hi


def circular_mad(values, octave=1200):
    """
    Mean absolute deviation from the circular mean (lower = more tightly clustered).

    Unlike circular_span (which is a range measure), this rewards having most values
    clustered near the mean even when a few outliers are present.  A single outlier
    at the far end of the circle contributes one large distance to the average, but
    the remaining tightly-clustered values keep the mean low.

    Handles the octave-boundary wrap: values near 0 and near `octave` are treated
    as close, matching the behaviour of circular_span.
    """
    if len(values) < 2:
        return 0.0
    theta = np.array([2.0 * np.pi * v / octave for v in values])
    mean_sin = np.mean(np.sin(theta))
    mean_cos = np.mean(np.cos(theta))
    mean_angle = np.arctan2(mean_sin, mean_cos) % (2.0 * np.pi)
    mean_cents = mean_angle * octave / (2.0 * np.pi)
    diffs = np.abs(np.array(values, dtype=float) - mean_cents) % octave
    diffs = np.minimum(diffs, octave - diffs)
    return float(np.mean(diffs))


def wrap1200(x):
    """Wrap values to [0, 1200) range."""
    return np.mod(x, 1200.0)

def wrap600(x):
    """Wrap values to [-600, 600) range."""
    w = np.mod(x, 1200.0)
    return np.where(w >= 600.0, w - 1200.0, w)

def wrap6(x):
    """Wrap values to [-6, 6) range (for pitch classes)."""
    w = np.mod(x, 12)
    return w - 12 if w >= 6 else w

def wrap12(x):
    """Wrap values to [0, 12) range (for pitch classes)."""
    return np.mod(x, 12)

def pitch_class_from_cents(cents, eps=1e-6):
    """Convert cent values to pitch classes (0-11) using half-up rounding."""
    cents = np.asarray(cents, dtype=float)
    wrapped = np.mod(cents + eps, 1200.0)
    pcs = np.floor((wrapped + 50.0) / 100.0).astype(int) % 12
    return pcs


def force_pitch_class_match(chord_in_cents, midi_notes):
    """Adjust cent values minimally so their rounded pitch classes match midi_notes % 12."""
    adjusted = np.array(chord_in_cents, dtype=float, copy=True)
    targets = np.array(midi_notes % 12, dtype=int)
    current_pcs = pitch_class_from_cents(adjusted)
    raw_deltas = (current_pcs - targets) % 12
    signed_deltas = np.where(raw_deltas > 6, raw_deltas - 12, raw_deltas)

    if signed_deltas.size > 0 and np.all(signed_deltas == signed_deltas[0]) and signed_deltas[0] != 0:
        shift_cents = -signed_deltas[0] * 100.0
        adjusted = (adjusted + shift_cents + 1200.0) % 1200.0
        current_pcs = pitch_class_from_cents(adjusted)

    current_octaves = np.floor_divide(adjusted, 1200.0)
    for idx, target_pc in enumerate(targets):
        current_pc = current_pcs[idx]
        if current_pc == target_pc:
                continue
        desired_cent = target_pc * 100.0
        current_mod = np.mod(adjusted[idx], 1200.0)
        shift = signed_delta_mod_1200(current_mod, desired_cent)
        adjusted[idx] += shift
        current_pcs[idx] = pitch_class_from_cents(adjusted[idx])
        if current_pcs[idx] != target_pc:
                adjusted[idx] = desired_cent + current_octaves[idx] * 1200.0
                current_pcs[idx] = target_pc
    return adjusted

# def cent_value_interval(interval, max_value=1200):
#       delta = int(wrap600(interval[0] - interval[1])) # wrap the difference, not the difference between wrapped values
#       moves = 1 if delta < 0 else -1
#       delta = np.abs(delta)
#       target = (interval[0] + (delta * moves)) % max_value
#       return delta, moves, target
def cent_value_interval(interval, max_value=1200):
    """Calculate interval between two cent values with wrapping."""
    wrapped = wrap600(interval[0] - interval[1])
    delta = np.asarray(wrapped, dtype=int)  # Convert to int array, not scalar
    moves = np.where(delta < 0, 1, -1)  # Element-wise comparison
    delta = np.abs(delta)
    target = (interval[0] + (delta * moves)) % max_value
    return delta, int(moves), target

def pitch_class_interval(interval, max_value=12):
    """Calculate interval between two pitch classes with wrapping."""
    delta = wrap6(interval[1] - interval[0])  # wrap the difference, not the difference between wrapped values
    moves = 1 if delta >= 0 else -1
    delta = abs(delta)
    target = (interval[0] + moves * delta) % max_value
    return delta, moves, target

def cent_interval_to_pitch_class(c1, c2):
    """Calculate pitch class difference between two cent values."""
    delta, moves, _ = cent_value_interval(np.array([c1, c2]))
    return pitch_class_from_cents(delta * moves)


def resolve_cent_conflicts_with_pcfunc(cent_values, pitch_class_from_cents):
    """
    Resolve conflicts where multiple cent values map to the same pitch class.
    Keeps the cent value closest to a 100-cent boundary.
    """
    adjusted = cent_values.copy()
    pitch_classes = pitch_class_from_cents(adjusted)
    unique_classes = np.unique(pitch_classes)
    
    for pc in unique_classes:
        idxs = np.where(pitch_classes == pc)[0]
        if len(idxs) > 1:
            # compute distance to nearest 100-cent boundary
            distances = np.abs(adjusted[idxs] - np.round(adjusted[idxs] / 100) * 100)
            # choose the index with the smallest distance
            keep_idx = idxs[np.argmin(distances)]
            keep_value = adjusted[keep_idx]
            # set all others to the chosen value
            adjusted[idxs] = keep_value
    
    return adjusted

def format_chord(chord_in_cents, num_spaces):
    """Format chord cent values as a space-separated string."""
    # Format each value in chord_in_cents to 4-character width
    cents_str = 'none'
    if chord_in_cents.dtype == float:
          chord_in_cents = np.round(chord_in_cents,0).astype(int)
    if num_spaces == 4:
          cents_str = ' '.join(f'{val:4d}' for val in chord_in_cents)
    elif num_spaces == 2:
          cents_str = ' '.join(f'{val:2d}' for val in chord_in_cents)
    return cents_str

def perturb(four_note_chord, spread=7):
    """
    Add random perturbations to a 4-note chord's cent values.

    Assumes input is tuned to 12-TET (100 cents per semitone). Perturbations are
    clipped to ±49 cents. Compresses to unique values before perturbing to avoid
    different cent values for the same MIDI value.
    """
    # this function assumes the arrival of a 4-note chord that is tuned to the 12 TET cent values, 100 cents per semi-tone. The adjustment is trimmed to no more than +- 49, 
    # most of the perturbations are near zero with scale=6, but can be close to 49 with scale=15
    # It compresses the chord to the unique values before the perturbations, then decompresses it after, so we don't end up with different cebt values for the same midi value.
      # start by compressing the chord to the unique values, but preserving the index and inverse needed to restore it's order and quantity
    compressed_chord, indices, inverse = np.unique(four_note_chord, axis=0, return_index=True, return_inverse=True)
    order = np.argsort(indices)
    compressed_chord = compressed_chord[order]
    
    remap = np.zeros_like(order)
    remap[order] = np.arange(len(order))
    inverse = remap[inverse]
    
    # do the perturbation
    if spread:
        temp_result = np.array([int(round(np.clip(rng.normal(loc=0, scale=spread), a_min = -49, a_max = 49) + note, 0)) for note in compressed_chord]) 
    else:
        temp_result = compressed_chord
    
    # restore the chord to it's original arrangement. For now we will just send this compressed chord through the tune_chord_sim_anneal
    # temp_result = temp_result[inverse] # restore this if you get in trouble later. 
    return np.array(temp_result % 1200), inverse

def compress_pitch_class(four_note_chord):
    """Compress a chord to unique pitch classes, preserving order of first occurrence."""
    compressed_chord, indices, inverse = np.unique(four_note_chord, axis=0, return_index=True, return_inverse=True)
    order = np.argsort(indices)
    compressed_chord = compressed_chord[order]
    
    remap = np.zeros_like(order)
    remap[order] = np.arange(len(order))
    inverse = remap[inverse]
    return compressed_chord, inverse

# This function clips all the notes in the notes_features_15 array to the min and max octaves and volumes for the voice
def clip_note_features(notes_features_15, voice_time):
    """
    Clip note features (octave, volume) to voice-specific limits.

    Adjusts octaves to min/max ranges and applies volume_factor offsets.
    Also handles edge case: if at max octave and cent value > 350, reduce octave by 1.
    """
    for inx in np.arange(notes_features_15.shape[0]): # once for every note with all its features.
        short_name, _ = dmu.show_voice_time_short_name(notes_features_15[inx,[6]], voice_time) # returns short_name only from the voice_time array 'fing1'
        logging.debug(f'{inx = }, {short_name = }\n{[round(feature,0) for feature in notes_features_15[inx,[6,4,5,14]]]}') # [[6, 4, 5, 14]] voice, note, octave, volume  array([[ 0., 86.,  5.,  7.],
        logging.debug(f'{voice_time[short_name]["min_oct"] = }, {voice_time[short_name]["max_oct"] = }, {voice_time[short_name]["volume_factor"] = }') # clipping octave volume information
        note_cents = notes_features_15[inx,4] # at some point I'll clip the octave if it's at the max and the note_cents is greater than 300 cents.
        logging.debug(f'before adjusting the volume by {voice_time[short_name]["volume_factor"] = }, {round(notes_features_15[inx,14],1) = }]')
        if notes_features_15[inx,14] > 0: notes_features_15[inx,14] += voice_time[short_name]["volume_factor"]
        logging.debug(f'after adjusting the volume {round(notes_features_15[inx,14],1) = }, before adjusting octave: {notes_features_15[inx,5] = }]')
        
        if notes_features_15[inx,5] > 0: # 0 means silence — don't promote it to min_oct
            notes_features_15[inx,5] = np.max((voice_time[short_name]["min_oct"], notes_features_15[inx,5]))
            notes_features_15[inx,5] = np.min((voice_time[short_name]["max_oct"], notes_features_15[inx,5]))
        logging.debug(f'after adjusting octave: {notes_features_15[inx,5] = }, cent value of note: {notes_features_15[inx,4] = }]')
        if notes_features_15[inx,5] == voice_time[short_name]["max_oct"] and note_cents > 350:
                notes_features_15[inx,5] -= 1 # take it down an octave it's at the max and has a high cent value
        logging.debug(f'{inx = }, {[round(feature,0) for feature in notes_features_15[inx,[6,4,5,14]]]}') #   
    logging.debug(f'in clip_note_features. {np.sum(notes_features_15[5]) = }')
    return notes_features_15

def build_octave_alteration_mask(repeats, voices, chorale, octave_stretch = 4, octave_reduce = 2, stay = 7):
    """
    Build a mask for octave alterations with random variations.

    Creates octave change values using normal distributions, then repeats them
    for specified durations. Each voice gets a rolled version of the mask.
    """
      
    octave_alteration_mask = np.empty(0, dtype = int)
    done = False
    mu = 6 # mean of the initial distribution - pick a higher number so you don't end up with negative probabilities
    sd = 2 # standard deviation

    while not done: # build up copies that extend to the end of the chorale, then trim to fit.
        p1 = rng.normal(mu, sd, octave_stretch)
        p1 = np.where(p1 >= 0, p1, np.zeros_like(p1)) # replace negative number with zero
        p1 = p1 / np.sum(p1)
        p2 = rng.normal(mu, sd, stay)
        p2 = np.where(p2 >= 0, p2, np.zeros_like(p2)) 
        p2 = p2 / np.sum(p2)
        # returns a single number 0,1,2,3,4,5 - 2 = -2,-1,0,1,2,3 rarely hitting the largest and smallest values
        some_octave_change = rng.choice(octave_stretch, p = p1) - octave_reduce
        some_repeat_value = (1 + rng.choice(stay, p = p2)) * repeats
        repeated_octave_change = np.repeat(some_octave_change, some_repeat_value, axis = 0)
        octave_alteration_mask = np.concatenate((octave_alteration_mask, repeated_octave_change), axis = 0) 
        done = octave_alteration_mask.shape[0] > chorale.shape[1] 
    octave_alteration_mask = octave_alteration_mask[:chorale.shape[1]] # cut off the excess array elements
    final_result = np.array([np.roll(octave_alteration_mask, iteration * repeats, axis = 0) for iteration in np.arange(voices)])
    logging.debug(f'End of build_octave_alteration_mask. {final_result.shape = }')
    return final_result

# the following is designed to build a mask that sets long strings of zeros and ones.
# the result is an octave mask that has long held notes followed by long rests, at least as long as the repeats value
# This is used in the woodwind_part to create the long held notes. It does not spread the octaves out
def build_long_mask(repeats, voices, chorale, p1 = [.5, .5], stay = 7, p2 =  [.1, .1, .2, .2, .2, .1, .1]):
    """
    Build a binary mask with long strings of 0s and 1s.

    Creates patterns of long held notes (1) followed by long rests (0),
    used for woodwind parts. Each voice gets a rolled version.
    """
    octave_alteration_mask = np.empty(0, dtype = int)
    done = False
    while not done:
        some_octave_change = rng.choice(2, p = p1)  # returns a zero or one, mostly zero
        #                                   
        some_repeat_value = (1 + rng.choice(stay, p = p2)) * repeats # pick a number 1-6 times the repeat value
        repeated_octave_mask = np.repeat(some_octave_change, some_repeat_value, axis = 0)
        octave_alteration_mask = np.concatenate((octave_alteration_mask, repeated_octave_mask), axis = 0) # build up the mask unti it is larger than needed
        done = octave_alteration_mask.shape[0] > chorale.shape[1] 
    octave_alteration_mask = octave_alteration_mask[:chorale.shape[1]] # cut off the excess array elements
    octave_alteration_mask = np.array([np.roll(octave_alteration_mask, iteration * repeats, axis = 0) for iteration in np.arange(voices)])
    return octave_alteration_mask

def build_long_mask_v2(repeats, voices, chorale, p1 = [.5, .5], stay = 12, p2 =  np.arange(12), variability=.5):
    """
    Build a binary mask with variable probabilities over time.

    Similar to build_long_mask but adds variability to p1 probabilities,
    creating more varied patterns across the chorale length.
    """
    p2 = p2 / np.sum(p2) # make sure p2 is normalized to sum to 1
    octave_alteration_mask = np.empty(0, dtype = int)
    done = False
    sigma = p1[1] # p1 is close to [0.9, 0.1]. This adds variety to the probabilities for each section
    while not done:
        p1_val = p1[0] + sigma * (np.random.rand() - 0.5) * 2  # generate a new p1 value close to the original one. It adds a random value, positive or negative to the p1[0] value
        if p1_val < 0: p1_val = -p1_val # can't handle negative probabilities
        p1_new = np.array([p1_val, 1 - p1_val])
        some_octave_change = rng.choice(2, p = p1_new)  # returns a zero or one, mostly zero. probability varies over the length of the piece
        some_repeat_value = (1 + rng.choice(stay, p = p2)) * repeats # pick a number 1-6 times the repeat value
        repeated_octave_mask = np.repeat(some_octave_change, some_repeat_value, axis = 0)
        octave_alteration_mask = np.concatenate((octave_alteration_mask, repeated_octave_mask), axis = 0)
        done = octave_alteration_mask.shape[0] > chorale.shape[1] 
    octave_alteration_mask = octave_alteration_mask[:chorale.shape[1]] # cut off the excess array elements
    octave_alteration_mask = np.array([np.roll(octave_alteration_mask, iteration * repeats, axis = 0) for iteration in np.arange(voices)])
    return octave_alteration_mask



# This functions fills out the gliss, upsamples, envelopes, and velocities for each note in as interesting a way as possible. It's no longer used, after modifying it to include glides 9/23
def add_features(voices_notes_features, guev_array):
    """
    Add glissando, upsample, envelope, and velocity features to notes.

    NOTE: This function is deprecated, replaced by add_features_glides.
    Assigns features based on note changes and break points, varying
    features over time.
    """
    gls, gls_p, ups, ups_p, env, env_p, vel, vel_p = np.moveaxis(guev_array, 0, 0)
    # logging.debug(f'gls, gls_p, ups, ups_p, env, env_p, vel, vel_p: {[value for value in (gls, gls_p, ups, ups_p, env, env_p, vel, vel_p)]}')
    # voices_notes_features shape = (4, 256, 2) (voices, notes, features (note, octave))
    break_point = voices_notes_features.shape[1] // env.shape[0] # # of notes divided by the shape of env
    notes = voices_notes_features[:,:,0] # the 0th feature is the note # (4, 256)
    octaves = voices_notes_features[:,:,1] # the 1th feature is the octave # (4, 256)
    # set the features for each note in the chorale, all voices
    gliss = np.zeros(notes.shape, dtype = int)
    upsample = np.zeros(notes.shape, dtype = int)   
    envelope = np.zeros(notes.shape, dtype = int)
    velocity = np.zeros(notes.shape, dtype = int)  
    
    # move from one set of features to the next. gls, ups, env, vel
    for voice in np.arange(notes.shape[0]):
        # for every note in the voice
        # logging.debug(f'first note in voice: {voice = } {notes[voice, 0] = }')
        gls_i = 0
        ups_i = 0
        env_i = 0
        vel_i = 0   
        prev_note = notes[voice, 0]
        prev_gls = rng.choice(gls[gls_i], p = gls_p[gls_i])
        prev_ups = rng.choice(ups[ups_i], p = ups_p[ups_i])
        prev_env = rng.choice(env[env_i], p = env_p[env_i])
        prev_vel = rng.choice(vel[vel_i], p = vel_p[vel_i])
        for note in np.arange(notes.shape[1]):
                if notes[voice, note] != prev_note:
                    # logging.debug(f'new note: {voice = }, {note = }, {notes[voice, note] = }, {gls_i = }')
                    gliss[voice, note] = rng.choice(gls[gls_i], p = gls_p[gls_i])
                    upsample[voice, note] = rng.choice(ups[ups_i], p = ups_p[ups_i])
                    envelope[voice, note] = rng.choice(env[env_i], p = env_p[env_i])
                    velocity[voice, note] = rng.choice(vel[vel_i], p = vel_p[vel_i])
                    prev_note = notes[voice, note]
                    prev_gls = gliss[voice, note]
                    prev_ups = upsample[voice, note]
                    prev_env = envelope[voice, note]
                    prev_vel = velocity[voice, note]
                else:
                    # logging.debug(f'{notes[voice, note] = }')
                    gliss[voice, note] = prev_gls
                    upsample[voice, note] = prev_ups
                    envelope[voice, note] = prev_env
                    velocity[voice, note] = prev_vel

                if note % break_point == 0 and note > 0:
                    # logging.debug(f'{note = }, {note % break_point = }, {env_i = } {env[env_i]}')
                    gls_i = np.min((gls.shape[0] - 1, gls_i + 1))
                    ups_i = np.min((ups.shape[0] - 1, ups_i + 1))
                    env_i = np.min((env.shape[0] - 1, env_i + 1))
                    vel_i = np.min((vel.shape[0] - 1, vel_i + 1))
                    # logging.debug(f'increased indices: {env_i = } {env[env_i]}')
    return np.stack((notes, octaves, gliss, upsample, envelope, velocity), axis = 0) 

# added 9/1/23 to include the glides for the woodwinds_part.
def add_features_glides(notes_octaves, glides, guev_array):
    """
    Add upsample, envelope, and velocity features to notes with glides.

    Similar to add_features but uses pre-computed glides array instead of
    generating glissando. Features change at note boundaries and break points.
    """
    gls, gls_p, ups, ups_p, env, env_p, vel, vel_p = np.moveaxis(guev_array, 0, 0)
    logging.debug(f'in add_features_glides. {notes_octaves.shape = }, {glides.shape = }, {guev_array.shape = }')
    # notes_octaves shape = (voices, notes, features (note, octave))
    break_point = notes_octaves.shape[1] // env.shape[0] # # of notes divided by the shape of env
    # split the octaves and notes into different array.
    notes = notes_octaves[:,:,0] # the 0th feature is the note # (4, 256)
    octaves = notes_octaves[:,:,1] # the 1th feature is the octave # (4, 256)
    # logging.info(f'consider simplifying this tuple unpacking here.')
    # notes_x, octaves_x = notes_octaves[:,:]
    # logging.info(f'{notes.shape = }, {octaves.shape = }, {notes_x.shape = }, {octaves_x.shape = }')
    # set the features for each note in the chorale, all voices
    upsample = np.zeros(notes.shape, dtype = int)   
    envelope = np.zeros(notes.shape, dtype = int)
    velocity = np.zeros(notes.shape, dtype = int)  
    
    # move a set of features to the notes based on break points: ups, env, vel
    for voice in np.arange(notes.shape[0]):
        # for every voice in the array
        # logging.debug(f'first note in voice: {voice = } {notes[voice, 0] = }')
        ups_i = 0
        env_i = 0
        vel_i = 0   
        prev_note = notes[voice, 0]
        prev_ups = rng.choice(ups[ups_i], p = ups_p[ups_i])
        prev_env = rng.choice(env[env_i], p = env_p[env_i])
        prev_vel = rng.choice(vel[vel_i], p = vel_p[vel_i])
        for note in np.arange(notes.shape[1]):
                # for every note in the voice
                if notes[voice, note] != prev_note:
                    upsample[voice, note] = rng.choice(ups[ups_i], p = ups_p[ups_i])
                    envelope[voice, note] = rng.choice(env[env_i], p = env_p[env_i])
                    velocity[voice, note] = rng.choice(vel[vel_i], p = vel_p[vel_i])
                    prev_note = notes[voice, note]
                    prev_ups = upsample[voice, note]
                    prev_env = envelope[voice, note]
                    prev_vel = velocity[voice, note]
                else:
                    upsample[voice, note] = prev_ups
                    envelope[voice, note] = prev_env
                    velocity[voice, note] = prev_vel

                if note % break_point == 0 and note > 0:
                    ups_i = np.min((ups.shape[0] - 1, ups_i + 1))
                    env_i = np.min((env.shape[0] - 1, env_i + 1))
                    vel_i = np.min((vel.shape[0] - 1, vel_i + 1))
    return np.stack((notes, octaves, glides, upsample, envelope, velocity), axis = 0) 

def build_glides_report(chorale_in_cents_slides, glides,  stored_gliss): # chorale_in_cents_slides.shape = (4, 258, 2), glides.shape = (4, 258), stored_gliss.shape = (5, 9)
    """
    Generate a detailed report of all glides/slides in the chorale.

    Logs glide function tables, chord positions, cent values, ratios, and statistics.
    """
    logging.debug(f'glides report') 
    logging.debug(f'{chorale_in_cents_slides.shape = }, {glides.shape = }, {stored_gliss.shape = }')
    max_glide = 0
    min_glide = 0
    logging.debug(f'List of the slides generated')
    logging.debug(f'glide#\tdecimal\tcents\tratio')
    for gl in stored_gliss:
        # glide num is 1500 and up, glide value is the ratio of the glide
        logging.debug(f'{int(gl[0])}\t{round(gl[8],4)}\t{int(dmu.ratio_to_cents(gl[8]))}\t{stringify(gl[8])}')
    logging.debug(f' # \tinst\tstart\tgls    \tdec  \tslide\tend\tslide')
    logging.debug(f'chrd\tvoice\tcents\t #\tratio\tcents\tcents\tratio')
    total_slides = 0
    for inx, glide_chord in zip(count(0,1), glides.T):
        if glide_chord.any():
                for inx2, glide in zip(count(0,1),glide_chord):
                    if glide != 0: 
                            gliss_index = np.where(stored_gliss == glide)[0]
                            # logging.info(f'{gliss_index = }, {glide = }')
                            gliss_ratio = stored_gliss[gliss_index, 8][0]
                            # logging.info(f'{gliss_factor = }')
                            gliss_cents = int(dmu.ratio_to_cents(gliss_ratio))
                            logging.info(f'{inx}\t{inx2}\t{chorale_in_cents_slides[inx2,inx,0]}\t{glide}\t{round(gliss_ratio,4)}\t{gliss_cents}\t{gliss_cents + chorale_in_cents_slides[inx2,inx,0]}\t{stringify(gliss_ratio)}')
                            max_glide = np.max([max_glide, gliss_cents])
                            min_glide = np.min([min_glide, gliss_cents])
                            total_slides += 1
    logging.info(f'{total_slides = }, {max_glide = }, {min_glide = }') 

# This function converts a corpus into a numpy array of 4-part chords, one column per sixteenth note.
# It only uses music21 (the previous version required a conversion to the mido library).
# Your own scores: Scores/{name}.mid (or any suffix below) is tuned by that name.
# A name with no file there comes from the music21 corpus.  Keep them under git:
# the Ray workers see only what k8s-git-sync-job.yaml pulls from origin/main.
# OFB_SCORES_DIR points elsewhere, e.g. at a scratch folder of test files.
SCORES_DIR = os.environ.get('OFB_SCORES_DIR') or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'Scores')
SCORE_SUFFIXES = ('.mxl', '.musicxml', '.xml', '.mid', '.midi', '.krn', '.abc')


def score_file(name):
    """The file in SCORES_DIR holding this score, or None if the corpus should supply it."""
    for suffix in SCORE_SUFFIXES:
        path = os.path.join(SCORES_DIR, name + suffix)
        if os.path.isfile(path):
            return path
    return None


def corpus_has(name):
    """True when the music21 corpus holds exactly one work by this name (bwv244.10, bwv262).

    One work may come in more than one format: bwv366 is bwv366.krn and bwv366.mxl,
    and getWork returns both.  That counts.  A name that matches several works
    (bwv244: bwv244.10.mxl, bwv244.15.mxl, ...) does not.  Until 21 Nov 2026 only a
    single file counted, and score_name stopped bwv366 as a typo.
    """
    try:
        found = m21.corpus.getWork(name)
    except Exception:
        return False
    if isinstance(found, (str, os.PathLike)):
        return True
    stems = {os.path.splitext(os.path.basename(str(p)))[0] for p in found or ()}
    return stems == {os.path.basename(name)}   # bach/bwv366 as well as bwv366


MUSICXML_SUFFIXES = ('.mxl', '.musicxml', '.xml')


def corpus_path(name):
    """The corpus file to read for this work: the MusicXML one when there is a choice.

    bwv277, bwv281 and bwv366 come as both .krn and .mxl, and corpus.parse takes
    the .krn.  The Humdrum copies have no part names or clefs and mark repeats
    where the MusicXML writes them out, so the same name gave a different score
    depending on which program read it (bwv366: 16 bars with a repeat against
    24).  Since 21 Nov 2026 every loader reads the MusicXML.  Returns None when
    getWork finds nothing; a str or Path otherwise.
    """
    try:
        found = m21.corpus.getWork(name)
    except Exception:
        return None
    if not isinstance(found, (list, tuple)):
        return found or None
    if not found:
        return None
    xml = [f for f in found if os.path.splitext(str(f))[1] in MUSICXML_SUFFIXES]
    return (xml or list(found))[0]


def score_name(version):
    """The score a version name refers to.

    A name longer than eight characters that is neither a file in SCORES_DIR nor
    a corpus work is cut to its first six (bwv262_t3_r1.500_lm19 -> bwv262).
    Until Nov 2026 the corpus check was missing, so every decimal-numbered
    chorale of nine characters or more was cut too: bwv245.14 was read as
    bwv245 (a different chorale) and bwv244.15 .. bwv244.62 all as bwv244.10.

    A name with no underscore is never cut: it is a score's own name, and if
    nothing has it that is a typo, so it stops with the nearest names.  Until
    20 Nov 2026 it was cut too, and bwv988-16 (the files are bwv988v16a and
    bwv988v16b) silently tuned and rendered all of bwv988, 54 minutes.
    """
    if score_file(version) is not None or corpus_has(version):
        return version
    if '_' not in version:
        import difflib
        names = sorted({os.path.splitext(f)[0] for f in os.listdir(SCORES_DIR)
                        if f.endswith(tuple(SCORE_SUFFIXES))})
        near = difflib.get_close_matches(version, names, n=6, cutoff=0.6)
        raise SystemExit(f'no score named {version!r} in {SCORES_DIR} or the music21 corpus'
                         + (f'; did you mean {", ".join(near)}?' if near else ''))
    if len(version) > 8:
        return version[:6]
    return version


def parse_score(name, keep_hidden=False):
    """A music21 score by name: from SCORES_DIR if it is there, otherwise the corpus.

    Notes marked invisible are removed unless keep_hidden.  MuseScore editions
    write an ornament out a second time as hidden notes in a spare voice so
    their own playback plays it (bwv858p: each trill's 32nds in a hidden voice
    2, under the visible note carrying the trill mark), and played as well, the
    trill sounded twice: once as WreckingCrew_v2's glide, once as key presses.
    Found in bwv846f, bwv847p, bwv848f, bwv858f and bwv858p (Nov 2026); the
    corpus has none.
    """
    path = score_file(name)
    if path:
        score = m21.converter.parse(path)
    else:
        found = corpus_path(name) if corpus_has(name) else None
        score = m21.converter.parse(found) if found else m21.corpus.parse(name)
    if not keep_hidden:
        drop_hidden_notes(score)
    return score


def drop_hidden_notes(score):
    """Remove the notes and chords marked invisible (playback-only realizations); returns how many."""
    hidden = [n for n in score.recurse().notes if n.style.hideObjectOnPrint]
    for n in hidden:
        n.activeSite.remove(n)
    return len(hidden)


GRIDS = (4, 8, 12, 16, 24, 32, 48)   # slots per quarter note that slots_per_quarter tries, coarsest first


def grid_slot(t, spq=4):
    """The slot holding score time t (quarter notes) on a grid of spq slots per quarter.

    Slot k covers [k/spq, (k+1)/spq).  A note sounding over [onset, end) covers
    slots grid_slot(onset) .. grid_slot(end)-1, which also copes with triplets and
    other durations off the grid (each slot takes whatever is sounding at its start).
    """
    return math.ceil(Fraction(t).limit_denominator(64) * spq)


def slots_per_quarter(stream):
    """The coarsest grid in GRIDS on which every note of the score gets a slot of its own.

    4 (sixteenths) for anything without shorter notes: the chorales, bwv846.
    On the sixteenth grid two 32nds starting in one sixteenth share a slot and the
    second is lost (until Nov 2026 bwv846f lost 37 notes, bwv847p 20, bwv848f 11);
    such a score gets 8 or 16, triplet sixteenths 12, and so on.
    """
    spans = []
    for p in stream.parts:
        for n in p.recurse().notes:
            if not isinstance(n, (m21.note.Note, m21.chord.Chord)):
                continue
            on = Fraction(n.getOffsetInHierarchy(p)).limit_denominator(64)
            end = on + Fraction(n.duration.quarterLength).limit_denominator(64)
            if end > on:
                spans.append((on, end))
    for spq in GRIDS:
        if all(math.ceil(a * spq) < math.ceil(b * spq) for a, b in spans):
            return spq
    return GRIDS[-1]


def score_rows(stream, spq=None):
    """
    The rows a score needs, as a list of (spans, parent), one per row.

    spans is [(first_slot, last_slot_exclusive, midi), ...] on the score's grid,
    spq slots per quarter note (default slots_per_quarter(stream): sixteenths
    unless the score has shorter notes).
    The score decides how many rows there are:

      * each part is a line, or one line per Voice if it has them: a keyboard
        staff can hold several independent lines (bwv846's left hand has two);
      * a chord in a line takes as many rows as it has notes, highest first, so
        a line that divides at the final bar gains a row for it.  parent is the
        index of the row such a divisi row belongs to, and None for a line's
        main row.

    Unpitched notes and notes too short to reach a slot make no row.
    """
    spq = spq or slots_per_quarter(stream)

    def slot(t):
        return grid_slot(t, spq)

    rows = []
    for p in stream.parts:
        lines = {}  # voice id, None outside any voice -> spans per chord note, highest first
        for n in p.recurse().notes:
            if isinstance(n, m21.chord.Chord):
                midis = sorted((pitch.midi for pitch in n.pitches), reverse=True)
            elif isinstance(n, m21.note.Note):
                midis = [n.pitch.midi]
            else:
                continue
            onset = n.getOffsetInHierarchy(p)
            a, b = slot(onset), slot(onset + n.duration.quarterLength)
            if b <= a:
                continue
            site = n.activeSite
            line = lines.setdefault(site.id if isinstance(site, m21.stream.Voice) else None, [])
            for k, midi in enumerate(midis):
                if k == len(line):
                    line.append([])
                line[k].append((a, b, midi))
        # A bar written without voices in a part that uses them elsewhere (bwv846's
        # last) continues the part's first voice rather than becoming a line of its own.
        if None in lines and len(lines) > 1:
            direct = lines.pop(None)
            first = next(iter(lines.values()))
            for k, spans in enumerate(direct):
                if k == len(first):
                    first.append([])
                first[k].extend(spans)
        for line in lines.values():
            main = len(rows)
            k = 0
            for spans in line:
                for packed in _unoverlap(spans):
                    rows.append((packed, None if k == 0 else main))
                    k += 1
    return rows


def _unoverlap(spans):
    """Split one row's spans into rows in which no two notes sound at once.

    A MIDI track carries no voices, so a held note and the notes played over it
    (bwv846's left hand: C held for two beats while E is struck a sixteenth
    later) arrive in one line, and in one row the later note would overwrite the
    held one.  Each note goes to the first row free at its onset, the higher
    note first when two start together.  A row with no overlaps comes back
    unchanged, so scores whose parts or voices are single lines read as before.
    """
    packed = []                               # [ends_at, spans]
    for a, b, midi in sorted(spans, key=lambda s: (s[0], -s[2])):
        for row in packed:
            if row[0] <= a:
                row[0] = b
                row[1].append((a, b, midi))
                break
        else:
            packed.append([b, [(a, b, midi)]])
    return [row_spans for _end, row_spans in packed]


def stream_to_midi_array(corpus, save_midi_file = False):
    """
    Convert a score to a (voices, n_slots) array of MIDI numbers.

    `corpus` names a file in SCORES_DIR or a music21 corpus work.  The score sets
    the number of rows (score_rows): a chorale in four plain parts has four, in
    soprano, alto, tenor, bass order.

    Row v is sampled on the score's grid, slots_per_quarter(stream) columns per
    quarter note: sixteenths unless the score has shorter notes (bwv846f: 64ths).
    Column k holds the MIDI number of the note that line is sounding at slot k, so every column is a chord
    that actually sounds in the piece and a held note repeats its MIDI number
    for as many columns as it lasts.  An int array cannot say "silence", so a
    rest is filled with the note that line played before it (a leading rest
    with the first note it will play), and sixteenths where every line rests are
    dropped at the start and end of the piece and held through in the middle.
    The fill moves nothing: every note still starts in its own column.  A divisi
    row doubles its line wherever the line is not divided.

    Which cells are filler is sounding_mask's job (same shape).  Since Nov 2026
    the tuner and the reports leave those cells out of their chords, so a voice
    resting for many bars (a concerto's tutti parts) no longer constrains chords
    it does not play in; --hold_rests restores the old reading, where every cell
    counted as a note.

    (Until 14 Sep 2026 this dealt the flattened notes of the whole score into
    whichever row had the fewest sixteenths so far, ignoring parts, rests and
    dotted rhythms; any chorale whose voices did not move in lockstep came out
    with columns stitched from neighbouring beats.  Chorales whose voices do
    move in lockstep produce exactly the same array either way.)
    """
    stream = parse_score(corpus) # Create the stream from the file or the corpus
    key = stream.analyze('key')
    root = key.tonic.midi % 12
    mode = key.mode
    my_part = stream.parts[0]
    ts_str = str(my_part[m21.meter.TimeSignature][0])
    time_sig = ts_str[ts_str.find(' '):-1]
    time_sig = time_sig[1:]
    logging.debug(f'{time_sig =}')

    rows = score_rows(stream)
    if not rows:
        raise ValueError(f'{corpus}: the score has no pitched notes')
    logging.info(f'{corpus}: {len(rows)} voices')
    n_slots = max(b for spans, _ in rows for _, b, _ in spans)

    chorale = np.zeros([len(rows), n_slots], dtype = int)
    for v, (spans, parent) in enumerate(rows):
        row = chorale[v]
        for a, b, midi in spans:
            row[a:b] = midi
        if parent is not None:
            # A divisi row: double its line wherever the line is not divided.  The
            # line's own row comes first in `rows`, so its rests are already filled.
            silent = row == 0
            row[silent] = chorale[parent][silent]
            continue
        # Fill rests: hold the previous note, and give a leading rest the first note.
        sounding = np.flatnonzero(row)
        row[:sounding[0]] = row[sounding[0]]
        for k in range(sounding[0], n_slots):
            if row[k] == 0:
                row[k] = row[k - 1]

    # Drop sixteenths at the start and end where nobody sounds.
    anyone = np.zeros(n_slots, dtype = bool)
    for spans, _ in rows:
        for a, b, _ in spans:
            anyone[a:b] = True
    first, last = np.flatnonzero(anyone)[[0, -1]]
    if first > 0 or last < n_slots - 1:
        logging.info(f'{corpus}: dropping {first} leading and {n_slots - 1 - last} trailing sixteenths of silence')
    chorale = chorale[:, first:last + 1]

    logging.info(f'{save_midi_file = }, ')
    if save_midi_file: 
        result = stream.write('midi', fp = corpus + '.mid')
        logging.info(f'Wrote out a midi file named {result = }')
    return chorale, root, mode, time_sig, stream

def sounding_mask(corpus, hold_rests=False):
    """Which cells of stream_to_midi_array's array are notes actually sounding.

    A (voices, N) bool array, aligned column for column with the MIDI array.
    False marks a cell that only fills a rest: the held previous note, the
    first note given to a leading rest, or a divisi row doubling its undivided
    line (the line's own row already carries that note).  Nothing in the MIDI
    array moves: a note after a rest still starts in its own column.

    hold_rests=True gives all True, the reading used until Nov 2026, when every
    cell counted as a note and a voice was scored as holding its last note
    through a rest.
    """
    stream = parse_score(corpus)
    rows = score_rows(stream)
    n_slots = max(b for spans, _ in rows for _, b, _ in spans)
    sounding = np.zeros([len(rows), n_slots], dtype=bool)
    for v, (spans, _parent) in enumerate(rows):
        for a, b, _midi in spans:
            sounding[v, a:b] = True
    anyone = sounding.any(axis=0)
    first, last = np.flatnonzero(anyone)[[0, -1]]
    sounding = sounding[:, first:last + 1]
    if hold_rests:
        sounding[:] = True
    return sounding


def rest_map(version, hold_rests=False):
    """sounding_mask for a name as load_chorale_in_cents reads it (same truncation).

    Cached per name: reports score many tunings of one piece."""
    return _cached_sounding_mask(score_name(version), bool(hold_rests), SCORES_DIR).copy()


@functools.lru_cache(maxsize=64)
def _cached_sounding_mask(version, hold_rests, _scores_dir):
    return sounding_mask(version, hold_rests=hold_rests)


def fill_rests(cents, chorale, sounding):
    """Give every non-sounding cell of a (voices, N) tuning a placeholder value.

    The tuner only sets the cells that sound; a rest's cells still need a
    number so the array keeps its shape and plays the score note for note
    (tuning_matches_score), and so a renderer that does not yet silence rests
    holds the voice's last tuned pitch as it always did.  Each placeholder is
    the tuned value of a sounding cell holding the same MIDI note: the row's
    nearest earlier one, else one in the same column (a divisi row's line),
    else the row's next one (a leading rest), else any note of that pitch
    class in the column, else 12-TET.  Placeholders are never scored.
    """
    out = np.array(cents, dtype=float, copy=True)
    midi = np.asarray(chorale)
    n_rows, n = out.shape
    for v in range(n_rows):
        for k in np.flatnonzero(~sounding[v]):
            m = midi[v, k]
            j = next((j for j in range(k - 1, -1, -1) if sounding[v, j] and midi[v, j] == m), None)
            if j is not None:
                out[v, k] = out[v, j]
                continue
            u = next((u for u in range(n_rows) if sounding[u, k] and midi[u, k] == m), None)
            if u is not None:
                out[v, k] = out[u, k]
                continue
            j = next((j for j in range(k + 1, n) if sounding[v, j] and midi[v, j] == m), None)
            if j is not None:
                out[v, k] = out[v, j]
                continue
            u = next((u for u in range(n_rows) if sounding[u, k] and midi[u, k] % 12 == m % 12), None)
            out[v, k] = out[u, k] if u is not None else (m % 12) * 100.0
    return out


def sounding_chord(cents_column, sounding_column=None):
    """The notes of one column that actually sound (all of them when no mask)."""
    col = np.asarray(cents_column)
    return col if sounding_column is None else col[np.asarray(sounding_column, dtype=bool)]


def score_columns(chord_scorer, cents, sounding=None, tolerance=1):
    """Each column's chord score over its sounding notes, for a (voices, N) array.

    A column where nothing sounds (a general pause inside the piece) scores 0.
    """
    cents = np.asarray(cents)
    scores = np.zeros(cents.shape[1])
    for i in range(cents.shape[1]):
        chord = sounding_chord(cents[:, i], None if sounding is None else sounding[:, i])
        scores[i] = chord_scorer.score_chord(chord, tolerance=tolerance) if len(chord) else 0.0
    return scores


def rests_mode_from_sidecar(npy_path):
    """'held' or 'honored', as the tuner recorded it beside a -opt.npy.

    Tunings written before Nov 2026 have no 'rests:' line; they were made with
    notes held through rests, so that is what they are scored with.
    """
    txt = os.path.splitext(npy_path)[0] + '.txt'
    try:
        with open(txt) as f:
            for line in f:
                if line.startswith('rests:'):
                    return line.split(':', 1)[1].strip()
    except OSError:
        pass
    return 'held'


def sounding_for_tuning(npy_path, chorale_name, shape=None):
    """The sounding mask a saved tuning was scored with, or None if every cell counts.

    Reads the rest rule from the tuning's sidecar (rests_mode_from_sidecar), so
    a report scores each tuning the way the tuner did.  None also when the score
    cannot be read or the mask does not fit `shape` (a tuning from an older
    reading of the score).
    """
    if rests_mode_from_sidecar(npy_path) == 'held':
        return None
    try:
        mask = rest_map(chorale_name)
    except Exception as e:                      # a name the corpus does not know
        logging.warning(f'no sounding mask for {chorale_name}: {e}')
        return None
    if (shape is not None and mask.shape != tuple(shape)) or mask.all():
        return None
    return mask


def tuning_matches_score(cents, chorale):
    """What fraction of a tuning's chords are the chords the score asks for.

    `cents` is a saved (voices, N) tuning, `chorale` the (voices, N) MIDI array
    from stream_to_midi_array.  A voice is counted right when its cent value is
    within half a semitone of the scale degree the score gives it, so a chord
    tuned as much as 50 cents from 12-TET still counts (the tuner does that,
    and pitch_class_from_cents rounds up at exactly 50).  1.0 means the tuning
    plays the piece; anything less means it was made from a different reading
    of the score and its chords are not Bach's.

    Length alone will not tell you: the pre-14 Sep 2026 reader dealt notes
    into rows without regard to voice, and for a chorale whose voices never
    rest (bwv432) that produced an array of the right length holding the
    wrong chords.
    """
    cents = np.asarray(cents, dtype=float)
    ref = np.asarray(chorale, dtype=float) % 12
    if cents.shape != ref.shape:
        return 0.0
    off = (cents / 100.0 - ref + 6.0) % 12.0 - 6.0
    return float((np.abs(off) <= 0.5 + 1e-6).all(axis=0).mean())


def measure_columns(corpus):
    """
    Which columns of stream_to_midi_array's output belong to which bar.

    Returns a list of (measure_number, first_column, end_column) in score order,
    measure numbers as music21 numbers them, end_column exclusive.  Sixteenths
    of silence before the first note are not columns of the array, so a bar is
    shifted or shortened accordingly; a bar that has ended before the first
    note is left out.
    """
    stream = parse_score(corpus)
    parts = list(stream.parts)

    spq = slots_per_quarter(stream)

    def slot(t):
        return grid_slot(t, spq)

    first = min(a for spans, _ in score_rows(stream, spq) for a, _, _ in spans)
    result = []
    for m in parts[0].getElementsByClass(m21.stream.Measure):
        a, b = slot(m.offset), slot(m.offset + m.duration.quarterLength)
        if b <= first:
            continue
        result.append((m.number, max(a, first) - first, b - first))
    return result

def _get_scale(root, mode):
    """Get a boolean array indicating which pitch classes are in the scale."""
    if mode == "major":
          c_scale = np.array([1, 0, 1, 0, 1, 1, 0, 1, 0, 1, 0, 1], bool)
    elif mode == "minor":
          c_scale = np.array([1, 0, 1, 1, 0, 1, 0, 1, 1, 0, 1, 0], bool)
    else:
          raise ValueError("`mode` must be either 'major' or 'minor'.")
    return np.roll(c_scale, root)

def pitch_in_scale(chord, root, mode):
    """Calculate the fraction of chord notes that are in the scale."""
    scale = _get_scale(root, mode.lower())
    note_count = 0
    in_scale_count = 0
    for note in chord:
          note_count += 1
          if scale[note % 12]:
                in_scale_count += 1
    if note_count < 1:
          return math.nan
    return in_scale_count / note_count

def get_keysig(root, mode):
    """Get the key signature (number of sharps or flats) for a root and mode."""
    #         ['C♮','C♯','D♮','D♯','E♮','F♮','F♯','G♮','G♯','A♮','A♯','B♮']
    major_keys = np.array([ [0,   0,   2,   0,   4,   0,   6,   1,   0,   3,   0,   5 ],  # sharps
                            [0,   5,   0,   3,   0,   1,   6,   0,   4,   0,   2,   0 ]])  # flats
    minor_keys = np.array([ [0,   4,   0,   6,   1,   0,   3,   0,   5,   0,   0,   2 ],  # sharps
                            [3,   0,   1,   6,   0,   4,   0,   2,   0,   0,   5,   0 ]])  # flats
    if mode == 'major':
          accidentals = np.array([major_keys[0][root],major_keys[1][root]])
    elif mode == 'minor':
          accidentals = np.array([minor_keys[0][root],minor_keys[1][root]])
    return np.max(accidentals), np.argmax(accidentals) # how many sharps or flats, flats set to true if it should be flats instead of sharps

def assign_chorale(version, save_midi_file = False):        #, quantization = 4):
    """
    Load a chorale from corpus and extract key information.

    Uses music21 (not mido) to parse corpus work and extract chorale,
    root, mode, time signature, and key information.
    """
# this is the new version that doesn't require mido, only music21. 
    if score_name(version) != version:
        # Said out loud: a misspelt file name in SCORES_DIR lands here and would
        # otherwise tune whatever corpus work the first six characters find.
        name = score_name(version)
        print(f'WARNING: no {version}.* in {SCORES_DIR} or the corpus; reading {name} instead')
        logging.warning(f'no score file for {version}; using {name}')
        version = name
    chorale, root, mode, time_sig, s = stream_to_midi_array(version, save_midi_file = save_midi_file)
    scale = _get_scale(root, mode.lower())
    accidentals, flats = get_keysig(root, mode)
    keys = set_accidentals(flats)
    logging.info(f'{version = }, {chorale.shape = }, {root = }, {keys[root] = }, {mode = }, {time_sig = }')
    return chorale, root, mode, time_sig, s, keys
# Load a chorale and return it in 12-TET cents. Until 26 Sep 2026 this read a
# {version}top-notes.npy file (and wrote one when missing); nothing used the
# cent values it held, so the file is gone and top_notes is computed here.
def load_chorale_in_cents(version, numpy_dir, save_midi_file=False):
    """
    Load a chorale and convert it to 12-TET cent values.

    numpy_dir is unused, kept so existing positional calls still work.
    Returns (chorale_in_cents, top_notes, chorale, root, mode, keys), where
    top_notes is shape (2, 12): row 0 the pitch classes by descending
    frequency in the chorale (absent ones last, by pc number), row 1 their
    12-TET cent values.
    """
    chorale, root, mode, time_sig, s, keys = assign_chorale(version, save_midi_file = save_midi_file)
    pc_counts = Counter(int(p) for p in (chorale % 12).flatten())
    sorted_pcs = sorted(range(12), key=lambda p: (-pc_counts.get(p, 0), p))
    top_notes = np.array([sorted_pcs, [p * 100 for p in sorted_pcs]])
    logging.debug(f'In load_chorale_in_cents. {[(keys[pc], cents) for pc, cents in top_notes.T]}')
    chorale_in_cents = (chorale % 12) * 100
    logging.info(f'{chorale_in_cents.shape = }, {chorale.shape = }')
    return chorale_in_cents, top_notes, chorale, root, mode, keys

# if you only want the delta
def cent_delta(a, b, max_value=1200):
    """Calculate the absolute interval between two cent values with wrapping."""
    delta, _, _ = cent_value_interval((a, b), max_value=max_value)
    return delta
# retrieve a list of valid indices to tonal_diamond from which to choose the best interval. 
class LowNumberRatioIntervals():
    """
    Class for selecting valid ratio intervals from the tonal diamond.
    
    Filters intervals based on pitch class constraints and cent delta limits,
    then sorts by consonance (limit score). Uses caching for performance.
    """
    def __init__(self, tonal_diamond):
        """Initialize with a tonal diamond."""
        self.tonal_diamond = tonal_diamond
        self.cache = {}  
        self.hits = 0
        self.misses = 0
      
    def _select_ratios(self, interval, cent_value_target_prev, tolerance, max_delta=33, ratio_factor=1.0, stability_factor=0.0):
        """
        Select valid ratio indices from tonal diamond for an interval.

        Applies three filters:
        1. Strict pitch class filter: interval must map to target pitch class
        2. Cent delta filter: target cent must be within max_delta of previous chord
        3. Sort by combined key: limit_score * ratio_factor + abs(ratio_cents - interval_cents) * (1/ratio_factor)
        + delta_from_prev * stability_factor  (when prev chord is available)
        """
        # midi_note = np.zeros(2, dtype=int)
        dbg = _debugging()
        num_ratios = 20 // 2 # changed from 30 to 20 12/11/25 this is to limit the number of ratios returned. This will return 20 ratios - made this increase from 15 to 30 on 12/1/25 to deal with the fact that we are returning fewer intervals because we are checking if the interval cent target is more than max_delta from the previous chord cent for the same pitch class as the target pitch class. 
            
        cent_value_delta, cent_value_moves, cent_value_target = cent_value_interval(interval)
        pitch_class_int = pitch_class_from_cents(interval)
        pitch_class_delta, pitch_class_moves, pitch_class_target = pitch_class_interval(pitch_class_int)
        if dbg: logging.debug(f'In _select_ratios. {interval = }, {cent_value_delta = }, {cent_value_moves = }, {cent_value_target = }')
        if dbg: logging.debug(f'{pitch_class_delta = }, {pitch_class_moves = }, {pitch_class_target = }')
        # best_ratio_index returns the index to the lowest number ratio within +/- tolerance range in the tonal diamond. It returns just one index value. This is the starting point to finding the optimum ratio.
        initial_ratio_index = best_ratio_index(cent_value_delta, tolerance, self.tonal_diamond) 
        indices_to_tonal_diamond = np.array(list(sequence_generator(num_ratios))) # returns 2*num_ratios values, up and down. It basically starts at the ideal ratio and provides indexes to ratios that are higher and lower.
        # increment the list of 0,-1, 1, -2, 2 to the target index into tonal_diamond
        indices_to_tonal_diamond += initial_ratio_index 
        if dbg: logging.debug(f'in _select_ratios. after recentering: {indices_to_tonal_diamond = }')
        # clip indices_to_tonal_diamond to one less than tonal_diamond.shape[0] so you don't use non-existing ratios
        indices_to_tonal_diamond = indices_to_tonal_diamond[(indices_to_tonal_diamond >= 0) & (indices_to_tonal_diamond < self.tonal_diamond.shape[0])]  # was 65 before 12/1/25
        if dbg: logging.debug(f'in _select_ratios. after clipping: {indices_to_tonal_diamond = }')
        # create a list of booleans indicating valid ratios based on keeping the same midi values.
        # we need to offset this by the cents up or down that all four midi notes dictate.
        if dbg: logging.debug(f'in _select_ratios: before creating list of allowed_intervals: {pitch_class_delta = }, {[limit_format(inx) for inx in self.tonal_diamond[indices_to_tonal_diamond]]}')
        if dbg: logging.debug(f'intervals: {interval[0] = }, {interval[1] = }, {cent_value_moves = } {pitch_class_moves = }, {pitch_class_delta}, {pitch_class_target = }')
        # changed section on 12/1/25 - 12/3/25
        
        # Step 1: strict pitch-class filter
        allowed_intervals = np.array([pitch_class_from_cents(interval[0] + self.tonal_diamond[inx,1] * cent_value_moves) == pitch_class_target for inx in indices_to_tonal_diamond])
        
        indices_after_pitch_class = indices_to_tonal_diamond[allowed_intervals]
        if dbg: logging.debug(f'after step 1. strict pitch class filter. {interval[0] = }, {interval[1] = } {pitch_class_delta = }, {indices_after_pitch_class = }')
        if indices_after_pitch_class.size == 0:
                if dbg: logging.debug(f'in _select_ratios: no allowed intervals after step 1 pitch class filter. returning empty list.')
                return np.array([], dtype=int), cent_value_moves
        if dbg: logging.debug(f'in _select_ratios: after creating list of allowed_intervals:, {[limit_format(inx) for inx in self.tonal_diamond[indices_after_pitch_class]]}')
        if dbg: logging.debug(f'about to step 2. compare with previous cent {pitch_class_moves = }, {cent_value_target_prev = }')

        # Step 2: cent-delta filter (only applied to survivors)
        stability_deltas = None  # will be set when prev chord is available
        if cent_value_target_prev is None:
                indices_after_cent_delta = indices_after_pitch_class
        else:
            prev_array = np.atleast_1d(cent_value_target_prev).astype(float)
            if prev_array.size == 0:
                indices_after_cent_delta = indices_after_pitch_class
            else:
                deltas = []
                for inx_candidate in indices_after_pitch_class:
                    candidate_cent = (
                        interval[0]
                        + self.tonal_diamond[inx_candidate, 1] * cent_value_moves
                    ) % 1200
                    min_gap = np.min([
                        cent_delta(candidate_cent, prev_cent)
                        for prev_cent in prev_array
                    ])
                    deltas.append(min_gap)
                deltas = np.asarray(deltas)
                if deltas.shape[0] < 5:
                    if dbg: logging.debug(f'{deltas.shape = }, {deltas = }')
                mask_cent_delta = deltas <= max_delta
                if dbg: logging.debug(f'{mask_cent_delta}')
                indices_after_cent_delta = indices_after_pitch_class[mask_cent_delta]
                stability_deltas = deltas[mask_cent_delta]  # reuse in sort key
        if indices_after_cent_delta.size == 0:
            if dbg: logging.debug(f'in _select_ratios: no allowed intervals after step 2 cent delta filter. returning empty list.')
            return np.array([], dtype=int), cent_value_moves
        # Step 3: sort by combined key: limit_score * ratio_factor + distance_from_interval * (1/ratio_factor)
        #         + stability_deltas * stability_factor (when prev chord is available)
        dist_factor = 1.0 / ratio_factor if ratio_factor > 0 else 0.0
        candidate_cents = self.tonal_diamond[indices_after_cent_delta, 1]
        candidate_limits = self.tonal_diamond[indices_after_cent_delta, 2]
        sort_keys = candidate_limits * ratio_factor + np.abs(candidate_cents - cent_value_delta) * dist_factor
        if stability_factor > 0 and stability_deltas is not None:
            sort_keys = sort_keys + stability_deltas * stability_factor
        sorted_indices = indices_after_cent_delta[np.argsort(sort_keys)]

        # end of changed section on 12/1/25 - 12/3/25
        # sorted_indices = indices_to_tonal_diamond[np.argsort(self.tonal_diamond[indices_after_cent_delta, 2])] # sort based on sum of numerator and denominator
        
        # added 12/2/25 to ensure ratios that are far from the previous chord get allowed    
        if dbg: logging.debug(f'in _select_ratios: {sorted_indices = }, {cent_value_moves = }')
        if dbg: logging.debug(f'in _select_ratios: allowed intervals: {[limit_format(inx) for inx in self.tonal_diamond[sorted_indices]]}')
        return sorted_indices, cent_value_moves

    def select_ratios(self, interval, cent_value_target_prev, tolerance, max_delta=33, ratio_factor=1.0, stability_factor=0.0): # We already passed tonal_diamond when we constructed the object.
        """
        Select valid ratio indices with caching.

        Wrapper around _select_ratios that caches results based on interval,
        previous chord, tolerance, max_delta, ratio_factor, and stability_factor.
        """
        interval_key = tuple(int(x) for x in np.asarray(interval, dtype=int))
        if cent_value_target_prev is None:
                target_key = None
        else:
                target_array = np.atleast_1d(cent_value_target_prev)
                if target_array.size == 0:
                    target_key = None
                else:
                    target_key = tuple(int(np.round(val)) % 1200 for val in target_array)
        key = (interval_key, target_key, int(tolerance), int(max_delta), float(ratio_factor), float(stability_factor))
        if key in self.cache:
                self.hits += 1
                return self.cache[key]
        else:
                self.misses += 1
                result = self._select_ratios(interval, cent_value_target_prev, tolerance, max_delta=max_delta, ratio_factor=ratio_factor, stability_factor=stability_factor)
                self.cache[key] = result
                return result
      
    def reset_cache(self):
        """Clear the cache and its hit/miss counters."""
        self.cache = {}
        self.hits = 0
        self.misses = 0
            
    def return_cache_results(self):
        """Get cache statistics."""
        return self.hits, self.misses

def unique_pitch_classes_for(n_voices):
    """Whether a piece with n_voices rows is scored one value per pitch class.

    A four-voice chorale keeps the original rule (every pair of voices, doubled
    notes included), so its saved tunings and ratchet history stay comparable.
    Past four rows the doubles are mostly divisi copies of one line, and counting
    each copy's intervals again over-weighted that line (bwv846: mean chord score
    110 counting every row, 26 counting each pitch class once).
    """
    return n_voices > 4


def unique_pitch_class_chord(cent_values_chord):
    """One cent value per pitch class, in order of first appearance.

    Returns (reduced, inverse) with reduced[inverse] the same length as the
    input: each voice maps to the first voice holding its pitch class.
    """
    cents = np.asarray(cent_values_chord)
    pcs = pitch_class_from_cents(cents)
    slot_of, first_voice = {}, []
    inverse = np.empty(len(cents), dtype=int)
    for v, pc in enumerate(pcs):
        if int(pc) not in slot_of:
            slot_of[int(pc)] = len(first_voice)
            first_voice.append(v)
        inverse[v] = slot_of[int(pc)]
    return cents[first_voice], inverse


class ChordScorer():
    """
    Class for scoring chords based on interval consonance.

    Scores chords by finding intervals between all note pairs and summing
    their limit scores from the tonal diamond. Uses caching for performance.

    With unique_pitch_classes=True a chord is first reduced to one note per pitch
    class, so C E G C scores C-E, C-G and E-G once each.  See
    unique_pitch_classes_for for when that rule applies.
    """
    def __init__(self, tonal_diamond, unique_pitch_classes=False):
        """Initialize with a tonal diamond."""
        self.tonal_diamond = tonal_diamond
        self.unique_pitch_classes = unique_pitch_classes
        self.cache = {}
        self.hits = 0
        self.misses = 0
      
      # this function takes in an interval and tolerance value
      # it tries to find the lowest scoring interval within the provided tolerance, rather than the exact interval provided.
      # It returns that index value and a boolean indicating if it found that interval within the tolerance of a ratio in the tonal diamond
      # If it doesn't find that a legitimate ratio, returns the result of the searchsorted function and the boolean is set to false. 
    def find_best_interval(self, distance, tolerance):
        """
        Find the best matching interval in the tonal diamond.

        Searches for the interval closest to the given distance within tolerance.
        """
        dbg = _debugging()
        distance = abs(distance)

        # Find the absolute difference to every cent value in tonal_diamond
        diffs = np.abs(self.tonal_diamond[:, 1] - distance)

        # Get the index of the closest entry
        best_idx = np.argmin(diffs)
        best_diff = diffs[best_idx]

        if best_diff <= tolerance:
                # Within tolerance → success
                _, _, interval_score = self.tonal_diamond[best_idx]
                if dbg: logging.debug(f'found an interval within {tolerance = } returning {best_idx = }, with {interval_score = }')
                return best_idx, True
        else:
                # Outside tolerance → fail
                if dbg: logging.debug(f'closest interval to {distance} was {limit_format(self.tonal_diamond[best_idx])}. but {tolerance = } < {best_diff = }')
                return best_idx, False
            
    def _score_chord(self, cent_values_chord, tolerance=1, method=combinations):
        """
        Score a chord by summing interval limit scores.

        Calculates all intervals between note pairs and sums their limit scores.
        Adds penalty (1000) for intervals not found in tonal diamond.
        """
        dbg = _debugging()
        score = 0
        for notes in method(cent_values_chord, 2):  # this used to be combinations(cent_values_chord, 2):
            cent_value_interval_pair = np.array([notes[0], notes[1]]) 
            cent_value_delta, cent_value_moves, cent_value_target = cent_value_interval(cent_value_interval_pair)
            if dbg: logging.debug(f'In _score_chord. {cent_value_delta, cent_value_moves, cent_value_target = }')
            found = False
            if cent_value_delta > 0:
                best_index = 0
                best_index, found = self.find_best_interval(cent_value_delta, tolerance)
                if dbg: logging.debug(f'In _score_chord. {best_index = }, {found = }')
                if found and dbg: logging.debug(f'In _score_chord. found cent value for interval: {limit_format(self.tonal_diamond[best_index])}')
                if not found:
                        score += 1000  
                score += self.tonal_diamond[best_index, 2]  
                if dbg: logging.debug(f'{score = }')
        return round(score, 1)
      
    def score_chord(self, cent_values_chord, tolerance=1, method=combinations):
        """
        Score a chord with caching.

        Wrapper around _score_chord that caches results based on chord values,
        tolerance, and method.
        """
        if self.unique_pitch_classes:
            cent_values_chord = unique_pitch_class_chord(cent_values_chord)[0]
        key = (tuple(cent_values_chord), tolerance, method)
        # logging.info(f'In score_chord function. {tolerance = }, {cent_values_chord = }')
        if key in self.cache:
                self.hits += 1
                return self.cache[key]
        
        else:
                self.misses += 1
                result = self._score_chord(cent_values_chord, tolerance=tolerance, method=method)
                self.cache[key] = result
                return result
            
    def reset_cache(self):
        """Clear the cache and its hit/miss counters."""
        self.cache = {}
        self.hits = 0
        self.misses = 0
      
    def return_cache_results(self):
        """Get cache statistics."""
        return self.hits, self.misses
            
      
# this is obsolete and should be removed in favor of the class ChordScorer_v2 above:
def score_chord_cents_v2(chord_1200, tonal_diamond, tolerance = 1):
    """
    Score a chord by summing interval limit scores.

    NOTE: This function is obsolete. Use ChordScorer class instead.
    Calculates all intervals between note pairs and sums their limit scores.
    """
    score = 0
    logging.debug(f'{tonal_diamond.shape = }')
    for inx, notes in zip(count(0,1), combinations(chord_1200, 2)): # compare every note in the chord to every other note in the chord two at a time, 6 compares for a 4 note chord
    # for notes in permutations(chord_1200,2): # just gives 2x the score from combinations. No new information., 
        distance = abs(notes[0] - notes[1])
        # need to search for this distance in the tonal_diamond_cents array
        logging.debug(f'{inx}: {notes = }, {distance = }')
        found = False
        index_to_limits = 0
        if distance > 0:
            best_choice = 9_999
            best_index = 0
            # for gap in np.array([0, -1 * tolerance, tolerance]): # it checks the distance plus or minus tolerance
            for gap in np.arange(-1 * tolerance, tolerance + 1, 1):
                logging.debug(f'{inx}: checking near distances. {gap = }')
                logging.debug(f'{inx}: {np.searchsorted(tonal_diamond[:,1], distance + gap) = }')
                index_to_limits = np.min([np.searchsorted(tonal_diamond[:,1], distance + gap), tonal_diamond.shape[0] - 1])
                logging.debug(f'{inx}: {index_to_limits = }, {distance + gap = }') # gap = 0, distance = 316, index = 56
                if index_to_limits >= tonal_diamond.shape[0]:
                        logging.debug(f'{inx}: {index_to_limits = }, should not exceed {tonal_diamond.shape = }')
                if tonal_diamond[index_to_limits, 1] == distance + gap: # example: 316 is in the table
                    found = True
                    interval_score = tonal_diamond[index_to_limits][2]
                    if interval_score < best_choice:
                        best_choice = interval_score
                        best_index = index_to_limits
                    logging.debug(f'{inx}: found a cent in the table. {limit_format(tonal_diamond[best_index])}')
                    # break
            if not found:
                score += 1000 # this is a stopgap remedy to prevent moving a note. 
                logging.debug(f'{inx}: {notes} could not find the interval in the ratio table. {distance = }, closest distance found: {tonal_diamond[index_to_limits, 1]}')
            logging.debug(f'{notes[0]}, {notes[1]}, {distance = }, {tonal_diamond[best_index, 2]}')
            score += tonal_diamond[best_index, 2] # 2 is num_den for this discovered interval
            logging.debug(f'{inx}: {best_choice = } num_den: {tonal_diamond[best_index, 2]}, {score = }')
    logging.debug(f'in score_chord_cents_v2. {score = }') # 8/19/23 should I make this division? 8/27/23: no, it's not necessary.
    logging.debug(f'at end of score_chord_cents_v2.')
      
    return round(score,1)



# print just the necessaries                  
def print_simple_report(best_results, best_scores, keys, chord_scorer, tonal_diamond, print_intervals=True,\
      print_to_output=0, worse_count=30, tolerance = 0):
    """
    Print a simplified report of chord scores.

    Prints chord information and lists the worst-scoring chords.
    """
      
    prev_chord = None
    total_score = 0
    chord_num = 0
    max_measured_score = 0
    max_measured_chord = 0
    # limit_denominator = 50
    score_results = []
    logging.info(f'Chord# Midi Notes       Note Names                    Cent Values       Score')
    for inx, chord, best_score in zip(count(0,1), best_results, best_scores):
        if np.array_equal(prev_chord, chord):
            pass
        else:
            total_score += best_score
            max_measured_score = np.max([best_score, max_measured_score])
            if best_score == max_measured_score: max_measured_chord = inx
            if print_to_output > 0:
                logging.info(f'{inx}:\t{[int(round(note/100)) % 12 for note in chord]}\t{[keys[int(round(note/100)) % 12] for note in chord]}\t{np.array2string(chord)}\t{best_score}')
            print_to_output -= 1
            if print_intervals:
                pass
                
            chord_num += 1 # only count unique chords in the total and average values
            prev_chord = chord.copy()
            score_results.append((best_score, inx))
    # best_score = np.array([score_chord_cents_v2(chord,tonal_diamond) for chord in best_results])
    logging.debug(f'Chord shape: {best_results.T.shape}, Chord scores: {best_scores.shape}')
    # score_num = 15
    start_value = 0
    chord_numbers = np.arange(best_results.T.shape[1])
    sorted_indices = np.argsort(best_scores)[::-1][:worse_count]
    chorale_in_cents_sorted = best_results.T[:, sorted_indices]
    scores_sorted = best_scores[sorted_indices]
    chord_numbers = chord_numbers[sorted_indices]
    logging.info(f'These are top {worse_count} scores sorted by scores, highest at the top')
    logging.info(f'chord\tnote numbers\t\tnote names\t\t\tscores')
    for inx, chord_num, chord, score in zip(count(start_value,1), chord_numbers, chorale_in_cents_sorted.T, scores_sorted):
        if not np.array_equal(chord, prev_chord):
            chord_12 = np.array([int(round(note / 100,0)) for note in chord])
            logging.info(f'{inx}: {np.array2string(chord_num)}\t{[int(round(note, 0) % 12) for note in chord_12]}\t{[keys[int(round(note, 0) % 12)] for note in chord_12]}\t{np.array2string(score)}')
        prev_chord = np.copy(chord)

    prev_chord = np.zeros(4)
    chord_list = []
    for chord_num, score, chord in zip(chord_numbers, scores_sorted, chorale_in_cents_sorted.T):
        if not np.array_equal(chord, prev_chord):
            chord_list.append(chord_num)
        prev_chord = chord.copy()
    logging.info(f'Here are the worst chords in a list: include_list = np.array({chord_list})')
    logging.info(f'End of print_simple_report.')
    return score_results, total_score, chord_num, max_measured_score, max_measured_chord 
      
# this is all the necessaries.
def compress_chorale(chorale, chorale_in_cents):
    """
    Compress chorale and chorale_in_cents to unique rows.

    Finds unique chord patterns and creates mapping to restore original order.
    Useful for parallel processing of unique chords only.
    """
    """
    Compress chorale and chorale_in_cents to unique rows,
    preserving the order of first occurrence.

    Parameters
    ----------
    chorale : np.ndarray, shape (N, 4)
        Integer array of chorale rows.
    chorale_in_cents : np.ndarray, shape (N, 4)
        Parallel array aligned with chorale.

    Returns
    -------
    unique_chorale : np.ndarray, shape (M, 4)
        Unique rows of chorale, in order of first appearance.
    unique_cents : np.ndarray, shape (M, 4)
        Corresponding rows from chorale_in_cents.
    inverse : np.ndarray, shape (N,)
        Indices to reconstruct the original arrays from the unique ones.
    """
    unique_chorale, indices, inverse = np.unique(chorale, axis=0, return_index=True, return_inverse=True)

    # Preserve order of first occurrence
    order = np.argsort(indices)
    unique_chorale = unique_chorale[order]
    unique_cents = chorale_in_cents[indices[order]]

    # Remap inverse to match the new ordering
    remap = np.zeros_like(order)
    remap[order] = np.arange(len(order))
    inverse = remap[inverse]

    return unique_chorale, unique_cents, inverse

# This is after we have called the parallelizer routine on the compressed list of chords
def decompress_chorale(unique_cents, inverse, tolerance=1):
    """
    Restore chorale_in_cents to its original shape from compressed form.

    Reconstructs the full chorale_in_cents array using processed unique chords
    and the inverse mapping.
    """
    cents_restored = unique_cents[inverse]
    
    
    return cents_restored
