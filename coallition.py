import sqlite3

conn = sqlite3.connect("./backup/Songs.db")
TEXT = r"""{\rtf1\ansi\deff0\sdeasyworship2
{\fonttbl{\f0 Tahoma;}}
{\colortbl ;}
{\pard\qc\qdef\sdewparatemplatestyle101{\*\sdasfactor 1}{\*\sdasbaseline 138}\sdastextstyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto I AM A LIVING TESTIMONY OF THE MANDATE OF CHRIST\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto INDEED WE ARE FREE FROM OPPRESSION\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto THE DEVIL IS UNDER OUR FEET\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto LIFE WE HAVE ABUNDANTLY, RICHES WE POSSESS\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto OUR HOPES AND DREAMS ARE BEING FULFILLED\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto IF WE STAND HERE IN THIS PLACE\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto TO PRAISE YOU TILL THE DAY YOU WILL COME\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs276{\*\sdfsreal 138}{\*\sdfsdef 138}\sdfsauto IT IS NOT ENOUGH\par}
}"""

def compare_utf8_ci(left, right):
    left = left.casefold()
    right = right.casefold()
    return (left > right) - (left < right)


conn.create_collation("UTF8_U_CI", compare_utf8_ci)


def append_two_to_title(rowid):
    conn.execute("UPDATE song SET presentation_id = ? WHERE rowid = ?", (0, rowid))
    conn.commit()


append_two_to_title(1)
conn.close()

