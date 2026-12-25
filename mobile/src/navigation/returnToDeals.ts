/** Back to the deals list, unless the user has already opened another screen in the Deals tab. */
export function returnToDeals(navigation: any, formKey: string) {
  const state = navigation.getState();
  if (state?.routes[state.index].key === formKey) {
    navigation.navigate('DealsList', { refreshAt: Date.now() });
  }
}
