#pragma once
#include <string.h>
#include "ui/language.h"

/* Keep each bilingual pair adjacent so Thumb needs one literal per label. */
#ifdef ENABLE_OLAFI
static __attribute__((noinline)) const char *K10_LabelPair(const char *s)
{
    return LCD_IS_ENGLISH ? s : s+strlen(s)+1;
}
#define K10_TEXT(en,zh) K10_LabelPair(en "\0" zh)
#else
#define K10_TEXT LCD_STR
#endif
