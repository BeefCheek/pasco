{
 "patcher": {
  "fileversion": 1,
  "appversion": {
   "major": 9,
   "minor": 0,
   "revision": 7,
   "architecture": "x64",
   "modernui": 1
  },
  "classnamespace": "box",
  "rect": [
   80.0,
   80.0,
   640.0,
   300.0
  ],
  "gridsize": [
   15.0,
   15.0
  ],
  "boxes": [
   {
    "box": {
     "id": "obj-1",
     "maxclass": "comment",
     "text": "buftest: open the rnbo~, then Export > Raspberry Pi (waynePi5).",
     "numinlets": 1,
     "numoutlets": 0,
     "patching_rect": [
      20,
      10,
      600,
      20.0
     ]
    }
   },
   {
    "box": {
     "id": "obj-2",
     "maxclass": "newobj",
     "text": "rnbo~ @title buftest2 @dumpoutlet 1",
     "numinlets": 1,
     "numoutlets": 4,
     "patching_rect": [
      20,
      50,
      260,
      22.0
     ],
     "outlettype": [
      "signal",
      "signal",
      "list",
      ""
     ],
     "varname": "rnbo_buftest2",
     "patcher": {
      "fileversion": 1,
      "appversion": {
       "major": 9,
       "minor": 0,
       "revision": 7,
       "architecture": "x64",
       "modernui": 1
      },
      "classnamespace": "rnbo",
      "rect": [
       100.0,
       100.0,
       760.0,
       360.0
      ],
      "gridsize": [
       15.0,
       15.0
      ],
      "title": "buftest2",
      "boxes": [
       {
        "box": {
         "id": "obj-1",
         "maxclass": "comment",
         "text": "buftest: is the sound of buffer~ slot_patte1 swappable on the Pi without re-export?",
         "numinlets": 1,
         "numoutlets": 0,
         "patching_rect": [
          20,
          10,
          600,
          20.0
         ]
        }
       },
       {
        "box": {
         "id": "obj-2",
         "maxclass": "newobj",
         "text": "buffer~ slot_patte1 1000 1",
         "numinlets": 1,
         "numoutlets": 2,
         "patching_rect": [
          20,
          50,
          194,
          22.0
         ],
         "outlettype": [
          "",
          "bang"
         ]
        }
       },
       {
        "box": {
         "id": "obj-3",
         "maxclass": "newobj",
         "text": "phasor~ 0.05",
         "numinlets": 2,
         "numoutlets": 1,
         "patching_rect": [
          220,
          50,
          96,
          22.0
         ],
         "outlettype": [
          "signal"
         ]
        }
       },
       {
        "box": {
         "id": "obj-4",
         "maxclass": "newobj",
         "text": "wave~ slot_patte1",
         "numinlets": 3,
         "numoutlets": 2,
         "patching_rect": [
          220,
          100,
          131,
          22.0
         ],
         "outlettype": [
          "signal",
          "signal"
         ]
        }
       },
       {
        "box": {
         "id": "obj-5",
         "maxclass": "newobj",
         "text": "param gain 0.5 @min 0 @max 1",
         "numinlets": 1,
         "numoutlets": 2,
         "patching_rect": [
          420,
          100,
          208,
          22.0
         ],
         "outlettype": [
          "",
          ""
         ],
         "saved_attribute_attributes": {
          "valueof": {
           "parameter_longname": "gain",
           "parameter_shortname": "gain",
           "parameter_mmin": 0,
           "parameter_mmax": 1,
           "parameter_type": 0
          }
         },
         "saved_object_attributes": {
          "parameter_enable": 1
         }
        }
       },
       {
        "box": {
         "id": "obj-6",
         "maxclass": "newobj",
         "text": "*~",
         "numinlets": 2,
         "numoutlets": 1,
         "patching_rect": [
          220,
          150,
          40,
          22.0
         ],
         "outlettype": [
          "signal"
         ]
        }
       },
       {
        "box": {
         "id": "obj-7",
         "maxclass": "newobj",
         "text": "cycle~ 1000",
         "numinlets": 2,
         "numoutlets": 1,
         "patching_rect": [
          520,
          150,
          89,
          22.0
         ],
         "outlettype": [
          "signal"
         ]
        }
       },
       {
        "box": {
         "id": "obj-8",
         "maxclass": "newobj",
         "text": "*~ 0.005",
         "numinlets": 2,
         "numoutlets": 1,
         "patching_rect": [
          520,
          180,
          68,
          22.0
         ],
         "outlettype": [
          "signal"
         ]
        }
       },
       {
        "box": {
         "id": "obj-9",
         "maxclass": "newobj",
         "text": "out~ 1",
         "numinlets": 1,
         "numoutlets": 0,
         "patching_rect": [
          220,
          230,
          54,
          22.0
         ]
        }
       },
       {
        "box": {
         "id": "obj-10",
         "maxclass": "newobj",
         "text": "out~ 2",
         "numinlets": 1,
         "numoutlets": 0,
         "patching_rect": [
          300,
          230,
          54,
          22.0
         ]
        }
       }
      ],
      "lines": [
       {
        "patchline": {
         "source": [
          "obj-3",
          0
         ],
         "destination": [
          "obj-4",
          0
         ]
        }
       },
       {
        "patchline": {
         "source": [
          "obj-4",
          0
         ],
         "destination": [
          "obj-6",
          0
         ]
        }
       },
       {
        "patchline": {
         "source": [
          "obj-5",
          0
         ],
         "destination": [
          "obj-6",
          1
         ]
        }
       },
       {
        "patchline": {
         "source": [
          "obj-6",
          0
         ],
         "destination": [
          "obj-9",
          0
         ]
        }
       },
       {
        "patchline": {
         "source": [
          "obj-8",
          0
         ],
         "destination": [
          "obj-9",
          0
         ]
        }
       },
       {
        "patchline": {
         "source": [
          "obj-6",
          0
         ],
         "destination": [
          "obj-10",
          0
         ]
        }
       },
       {
        "patchline": {
         "source": [
          "obj-8",
          0
         ],
         "destination": [
          "obj-10",
          0
         ]
        }
       },
       {
        "patchline": {
         "source": [
          "obj-7",
          0
         ],
         "destination": [
          "obj-8",
          0
         ]
        }
       }
      ]
     },
     "rnboversion": "1.4.3",
     "rnboattrcache": {},
     "saved_object_attributes": {
      "optimization": "O1",
      "parameter_enable": 1
     }
    }
   },
   {
    "box": {
     "id": "obj-3",
     "maxclass": "ezdac~",
     "numinlets": 2,
     "numoutlets": 0,
     "patching_rect": [
      20.0,
      110.0,
      45.0,
      45.0
     ]
    }
   },
   {
    "box": {
     "id": "obj-4",
     "maxclass": "newobj",
     "text": "print rnbodump",
     "numinlets": 1,
     "numoutlets": 0,
     "patching_rect": [
      200,
      110,
      110,
      22.0
     ]
    }
   }
  ],
  "lines": [
   {
    "patchline": {
     "source": [
      "obj-2",
      3
     ],
     "destination": [
      "obj-4",
      0
     ]
    }
   },
   {
    "patchline": {
     "source": [
      "obj-2",
      0
     ],
     "destination": [
      "obj-3",
      0
     ]
    }
   },
   {
    "patchline": {
     "source": [
      "obj-2",
      1
     ],
     "destination": [
      "obj-3",
      1
     ]
    }
   }
  ]
 }
}