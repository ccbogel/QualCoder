# QualCoder 4.1

**This is an _in development_ release note so executables are not made until 4.1 is actually released.
Notes below will be updated as functions are added and identified errors fixed.**

# Installation

QualCoder is released under the LGPL v3 license

## Windows

Attached to the end of the release page, you will find two options:

Executables will be available when a release is made.

QualCoder_4_1_Win_setup.exe: a Windows installer will set up QualCoder like any normal app, with entries in the start menu, etc.
QualCoder_4_1_Win_Portable.exe: A portable binary. Double-click to run and wait for 15 seconds.

On first use of the exe, Windows will ask you to allow to run QualCoder. This is because it is from an unknown publisher. It costs a lot of money to get a trusted publisher certificate - so that will not be possible for the foreseeable future.

The executable files are large downloads. Occasionally you might get a Unconfirmed12345.CRDOWNLOAD file issue. First, check the file is fully downloaded. If not, then Resume downloads in your browser. If it seems to be fully downloaded, then rename Unconfirmed12345.CRDOWNLOAD to the name that was expected and double-click to run. (e.g. to QualCoder_4_1_Win_Setup.exe)

## MacOS

Attached to the end of the release page, you will find two options:

Executables will be available when a release is made.

QualCoder_4_1_arm64.dmg: App bundle for newer Macs with Apple Silicon (M1 ... M4 processors)
We are not able to compile a binary for Intel-based Macs right now due to incompatibilities in the libraries we use.
The app bundles are compiled on macOS Sequoia. They might also work on Sonoma and Ventura.

If you do not have admin rights on your macOS. The solution is to move the folder to /Users/mylogin/Applications and delete the com.apple.quarantine attribute from the dmg (xattr - d com.apple.quarantine /Users/mylogin/Applications/qualcoder.app).

We are currently not able to sign the app bundles, so you will get a warning that QualCoder is from an unregistered developer. You have to manually allow the app to be executed, if your Gatekeeper is active. Follow these steps:

Double-click the downloaded dmg-file.

Drag QualCoder into the link to your applications.
Start QualCoder by double-clicking the app within your applications folder. You will get an error that QualCoder is from an unregistered developer. The app will not start.
Go to Settings -> Privacy and Security -> Scroll down until you see a message stating QualCoder was prevented from starting. Click on "open anyway".
From now on, QualCoder should start without issues.

**Alternatively, install from source:**

Use a virtual environment (commands in point 6 below). Not using a virtual environment may affect other Python software you may have installed.

1. Download and install the Python programming language. Please use recent Python versions, e.g. 3.13 or newer. Older versions may cause issues  [Python3](https://www.python.org/downloads/macos/). Download the latest "macOS 64-bit universal2 installer" for one of the above-mentioned Python versions and open it to install Python.

2. Download the QualCoder software from: https://github.com/ccbogel/QualCoder from the Green Code button. This is the newest, but not yet officially released code (occasionally coding errors creep in).  Click the green button "Code", and then "Download ZIP". **Alternatively**, choose the most recent release zip. See the right-hand side of this page for the link to Releases.

3. Unzip the folder to a location (e.g. downloads) by double-clicking it. 

4. Use the Terminal app (`Applications -> Utilities -> Terminal`).

5. In the terminal, move (using the `cd` command) into the QualCoder folder. You should be inside the QualCoder-4.1 folder, e.g. 

```bash
cd Downloads/QualCoder-4.1
```

6. Install the virtual environment and required python modules. 

The `python3` command uses the most recent installed version of Python. You can use a specific version on your macOS, if you have many Python versions installed, e.g. `python3.13`. To verify you are using the correct Python version type `which python3`, which should output: `/Library/Frameworks/Python.framework/Versions/3.<version>/bin/python3`. If the output is `/usr/bin/python3`, don't continue, since this is your system's Python and it is discouraged to use.

The install may take up to 10 minutes. 

```bash
python3 -m venv env # this creates the virtual environment with the name "env" in your current directory
source env/bin/activate # this activates the virtual environment "env", (env) should appear in front of your prompt
pip3 install --upgrade pip # optionally; pip and pip3 are equivalent withing a virtual environment
pip3 install -r requirements.txt
```

7. Run QualCoder from the command prompt

```bash
cd src
python3 -m qualcoder # python and python3 are equivalent withing a virtual environment
```

8. If running QualCoder in a virtual environment, to exit the virtual environment type:

```bash
deactivate
```

The command prompt will then remove the *(env)* wording.

**To start QualCoder again**

If you are not using a virtual environment:

```bash
cd Downloads/QualCoder-4.1
cd src 
python3 -m qualcoder
```

If you are using a virtual environment:

```bash
cd Downloads/QualCoder-4.1
source env/bin/activate
cd src 
python3 -m qualcoder
```

## Linux

- If you are on **Debian based system (Debian, Ubuntu / Lubuntu / ZorinOS, Linux Mint)** :
  Install pip. This is a tool that downloads extra python modules :  `sudo apt install python3-pip`
  If you are using audio or video, install VLC (download from site) or: `sudo apt install vlc`
  If you are using the alternative Ubuntu Desktop manager **Xfce** you may need to run this: `sudo apt install libxcb-cursor0`
- If you are on **Fedora** : **There is a problem with using VLC from python. The software crashes, we are unable to find a solution to this. So audio and video cannot be used within a QualCoder project on Fedora.**
- If you are on **Arch/Manjaro Linux** : If you are using audio or video, install VLC (download from site) or: `sudo pacman -S vlc` and Install pip and venv: `sudo pacman -S python python-pip python-virtualenv`
  
1. Download and unzip the Qualcoder folder. 

2. Then `cd` to the QualCoder folder.

For example, you may now be in this folder, where you unzipped QualCoder: 

yourcomputer:~Downloads/QualCoder-4.1

3a. Instead of the commands from 3b. onwards, run the shell file which will run all these below commands. Make this file executable (Right-click and go to Properties), then type the below command and press Enter: 

`./run_from_source_Linux.sh`

3b. Instead of using the shell script, you can enter each of these commands to set up the virtual environment and install python modules. The virtual environment will be in its own folder called env. Installing the required modules for the first time takes a while, maybe 10 minutes.

```
python3 -m venv env
source env/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

5. Move to the inner src folder, then:
```
cd src
python3 -m qualcoder
```

6. After using QualCoder deactivate the virtual environment.

`deactivate`

**Usage any time after the install, move to the QualCoder folder then:**

```
source env/bin/activate
cd src
python3 -m qualcoder
```

To exit the environment:

`deactivate`

You can also make a .desktop file for launching QualCoder:

Create a .Desktop file for launch, enter this command (adapt it according to the location of the source code folder):

`bash -c 'cd ~/.local/share/qualcoder/src/ && ~/.local/share/qualcoder/env/bin/python3 -m qualcoder'`

# Changes in this release

Overall, improved the user interface styling to give a modern look. Reduced the number of style options to three only, to make maintenance easier: native, original, dark.

Used AI to identify hard to see bugs, with fixes.

## Interface languages

Updated the French, Chinese, Japanese and Portuguese (Brazil) translations and added missing translation markers throughout the interface.

Thanks to fangconquerord on GitHub for updating the Chinese language translations and adding word segmentation for Chinese text in lexicometry. Chinese stopwords and CJK font fallback are also included for word clouds, image exports and charts.

Thanks to takahiroNS on GitHub for updating the Japanese language translations.

Thanks to BetoNetu for the Portuguese (Brazil) translations.

## User interface

Tables now use alternating row colours without gridlines or numbered vertical headers. Code colours are displayed as swatch boxes. Project contents now includes recent activity and AI agent chats, with timestamped AI chat messages.

## AI

Improved AI model access and settings, including custom reasoning effort values, blank temperature and top-p settings, more reliable parameter retries and background model loading.

Improved MCP tool schemas and call limits, long text analysis through multiple reads, and AI logging. AI communication is now independent of the interface language translations.

Updated embeddings to use SentenceTransformer directly for E5 models and removed the legacy embeddings importer.

## Code Text, Code A/V, Code PDF and Code Images

Added option to select multiple coded text and A/V segments and resize them, providing they all have exactly the same positions. Marker options now are: underline, marker (a strong coloured highlight of the coded text), marker light (a light coloured highlight of the coded text). Marker light is also supported in PDF coding.

Added Code Branch Filter to reduce tree clutter by showing only the selected branch.

Added image sizing options and PDF page numbers in headers for image-coded PDFs.

Ctrl+C now copies selected text.

## Link coded segments of text, images or audio/video

These links allow relation types, directionality, strength and additional memo notes. Links can be created from the coding windows, edited, deleted and exported to Excel. Coded segment links are also included when merging projects.

## Memo Manager

Redesigned the Memo Manager with search and filters, a formatted Markdown view, links between memos and navigation to coded segments. Dates, quotes and references can be inserted into memos. Memos can be exported to ODT individually, with their linked memos, or as a filtered list.

## Graph (Mind map)

The radial option now displays multiple radial graphs where there are multiple root nodes (root categories or codes). Layout organisers also handle branches without a hierarchy.

## Report Codes

More sort options: images by filename, PDF page and y value; audio/video timeline by case or filename, then start time value. Added descending code frequency sorting and fixed overlapping image detection to account for PDF page numbers.

Added an Overlapping Text Codes query to the default SQL queries.

## Coder comparisons

File selection is now available for Kappa on a subcorpus.

## Charts

Added cumulative bar charts. Sunburst and treemap charts now have optional word wrapping and high-resolution PNG export. Improved label wrapping and length limits for bar, pie, heatmap, hierarchy and cumulative charts.

Improved case selection for bar, pie, sunburst and treemap charts when one text file has multiple case portions assigned.

## File import

Improved transcript name imports and matching of transcript files for selected audio and video sources.

Added IRaMuTeQ format import through Manage Files > Import survey.

## REFI export / import

Improvements to REFI QDPX Project export and import. Several issues identified. Thanks to cybernative.ai for the improvement feedback.

Duplicate code or category names were previously not well handled. Now duplicate names have a suffix added on import.

Fixed coding positions when importing text with CRLF line endings and a BOM, improved newline handling on export, and removed the BOM from REFI text exports.

## References

Option to manually add a new reference. Improved reference editing and RIS export for authors and keywords.

## Text statistics (IRaMuTeQ methods)

The lexicometry dialog has five tabs: Corpus, Statistics, Graphs, Reinert classification and Topics. The corpus can be built from whole documents or from the coded texts of selected codes.

Text statistics: builds a corpus with total occurrences, active/supplementary forms, frequency table, hapax and breakdown by partition variable. Chi-square specificities are calculated per form and per modality of a partition variable (signed value, two-sided p-value, configurable probability threshold, default 0.05), sorted from most to least specific, with over/under-representation highlighting. CSV, HTML and ODT export are available.

Export to IRaMuTeQ: in the IRaMuTeQ text format.

Similarity graph: co-occurrence graph of forms within segments, association measure configurable (Jaccard, or chi2/phi-squared), adjustable edge threshold, Louvain community detection, halo of a selected form, with PNG export.

Correspondence analysis: CA of the lexical table (forms x modalities of a partition variable, or forms x segments) by SVD of the standardized residuals, eigenvalues/inertia table, factor map on axes 1x2. CSV, PNG export.

Topics tab (BERTopic): BERT-based topic modeling of the corpus - sentence-transformers embeddings, clustering (HDBSCAN when available, else KMeans), c-TF-IDF topic words; unit of analysis selectable (coded segments / whole documents / initial context units of about 40 occurrences); topic table with representative segments, topic-size chart, distribution of topics by variable. CSV export.

Reinert classification tab: descending hierarchical classification (CHD, Reinert 1983/1990) of the corpus - initial context unit segmentation (about 40 occurrences), forms x initial context unit matrix of active forms, top-down binary splits maximizing the chi-square between classes (initialised from the first CA axis, refined by iterative reassignment, up to about 10 classes), with class profiles (signed chi-square specificities), most representative initial context units per class, chi2/df summary, dendrogram of the classification tree and CA of forms x classes. CSV export.

KWIC concordance: search the corpus segments by whole words, phrases or regex, with case-sensitivity option, left/right word context, corpus-order or KWIC sorting, and CSV export.

Crosstabs and tests: frequency tables and contingency tables of the partition variables (code, case, document, file/case attributes), with row/column/total percentages, Pearson chi-square test of independence without continuity correction (as in IRaMuTeQ), Cramer's V, and the McNemar test for paired 2x2 tables.

MCA / AFCM: multiple correspondence analysis of selected categorical variables as the CA of the indicator matrix, factor map, and CSV/PNG export of modality coordinates.

Keyness of Reinert classes: characteristic forms of each CHD class (or of any variable modality) with four measures - chi-square and log-likelihood ratio G² (two-sided p-values), raw frequency, and document-proportion difference - sign, top n terms per side, optional p-value threshold, CSV export.

## Bug fixes

- macOS merge projects failed in 4.0. Fixed.

- emojis in text documents caused report and coding issues: (1) Code retrieval with surrounding text returned incorrect context; (2) resizing coded segments stored incorrect text because positions were incorrectly identified. Text handling has been improved, and a Special Function can update incorrectly stored coded text in older projects.

- Fixed a rare crash when an audio file is deleted.

- Fixed startup exception reporting before QApplication exists and a NoneType error in table context menus.


# Known issues

-

